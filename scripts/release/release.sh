#!/usr/bin/env bash
# Releases one component with blue/green: deploys the new version to the idle slot, tests it with
# synthetic traffic and the SLO gate, switches users to it, checks it again while it's live and rolls
# back if that fails. Users always end up on a slot that passed its checks.
# Usage: release.sh <backend|frontend> <image> <version> <namespace>
# Backend releases need FOOD_ITEM_ID (see synthetic-traffic.sh). TRAFFIC_SECONDS sets each test run (default 360).
# A version older than the live one is refused: going back is done with rollback.sh or a revert.
# Holds the production lock for the whole run (scripts/release/README.md, "One change at a time").
# Cancels a pending test data cleanup when it takes the lock and starts a new one at the end (cleanup-test-data.sh).
# Exit 0 if the version is live (or already was), 1 if it was not released.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
source "$here/helpers.sh"

# Everything is checked before the lock or the cluster is touched
[ "$#" -eq 4 ] || fail "usage: release.sh <backend|frontend> <image> <version> <namespace>"
component="$1"
image="$2"
version="$3"
namespace="$4"
require_component "$component"
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace required, got '$namespace'"
seconds="${TRAFFIC_SECONDS:-360}"
# The gate needs the traffic to have covered its 5 minute window plus 30 seconds
if ! [[ "$seconds" =~ ^[0-9]+$ ]] || (( seconds < 330 || seconds > 3600 )); then
  fail "TRAFFIC_SECONDS must be a whole number from 330 to 3600, got '$seconds'"
fi
if [ "$component" = backend ]; then
  [[ "${FOOD_ITEM_ID:-}" =~ ^[0-9a-fA-F]{24}$ ]] \
    || fail "set FOOD_ITEM_ID to the id of an existing food item for the backend's test traffic, got '${FOOD_ITEM_ID:-}'"
fi
out_dir="${OUT_DIR:-out}"
export OUT_DIR="$out_dir"
summary_file="$out_dir/release-$component.json"
mkdir -p -- "$out_dir"

started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
stage=start
result=error
reason="stopped before the release finished"
preview_gate=skipped
live_gate=skipped
live=""
live_version=""
candidate=""
# The idle slot's version, image and replicas just before deploy-candidate.sh runs, empty if they couldn't be read
candidate_before=""
have_lock=false
keep_lock=false
# The production lock (the production-change Lease from helpers.sh). Every script this one runs takes it under the
# same LOCK_HOLDER, which renews it instead of being refused. A caller that set LOCK_HOLDER already holds the lock
# and releases it itself; otherwise this run names itself and releases it in finish.
own_lock=false
if [ -z "${LOCK_HOLDER:-}" ]; then
  own_lock=true
  if [ -n "${GITHUB_RUN_ID:-}" ]; then
    LOCK_HOLDER="release $component GitHub run $GITHUB_RUN_ID.${GITHUB_RUN_ATTEMPT:-1}"
  else
    LOCK_HOLDER="release $component ${USER:-${USERNAME:-unknown}}@$(hostname):$$"
  fi
fi
export LOCK_HOLDER
# Nothing renews the lock while a step runs, so it must outlast the longest one: a test run and the k6 Job's start
[[ "$LOCK_SECONDS" =~ ^[1-9][0-9]*$ ]] || fail "LOCK_SECONDS must be a whole number of seconds, got '$LOCK_SECONDS'"
if (( LOCK_SECONDS < seconds + 600 )); then
  LOCK_SECONDS=$((seconds + 600))
fi
export LOCK_SECONDS

# Records the reason, so the result file says why the release stopped
stop() {
  reason="$1"
  fail "$1"
}

# Writes the outcome as JSON, and as a table in the GitHub job summary when there is one
write_summary() {
  local ended_at text
  ended_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  text="${reason//\\/\\\\}"
  text="${text//\"/\\\"}"
  text="${text//$'\n'/ }"
  printf '{"component":"%s","namespace":"%s","version":"%s","image":"%s","previous_slot":"%s","previous_version":"%s","candidate_slot":"%s","result":"%s","reason":"%s","preview_gate":"%s","live_gate":"%s","started_at":"%s","ended_at":"%s","seconds":%s}\n' \
    "$component" "$namespace" "$version" "$image" "$live" "$live_version" "$candidate" "$result" "$text" \
    "$preview_gate" "$live_gate" "$started_at" "$ended_at" "$SECONDS" > "$summary_file"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    {
      echo "### $component $version: $result"
      echo
      echo "| | |"
      echo "| --- | --- |"
      echo "| Reason | ${reason//$'\n'/ } |"
      echo "| Was live | $live ($live_version) |"
      echo "| Candidate slot | $candidate |"
      echo "| Preview gate | $preview_gate |"
      echo "| Live gate | $live_gate |"
      echo "| Took | ${SECONDS}s |"
      echo
    } >> "$GITHUB_STEP_SUMMARY"
  fi
}

# Prints the slot users are on now. Tries 3 times, since cleanup acts on the answer, and fails if the
# Service can't be read, so a failed read is never taken for "not the candidate".
users_slot() {
  local slot attempt
  for attempt in 1 2 3; do
    slot="$(active_slot "$component" "$namespace" 2>/dev/null)" || slot=""
    if [ "$slot" = blue ] || [ "$slot" = green ]; then
      echo "$slot"
      return 0
    fi
    [ "$attempt" = 3 ] || sleep 2
  done
  return 1
}

# Called when the slot users are on can't be read: both slots stay as they are, and so does the lock
keep_both_slots() {
  log "could not read which slot users are on, so both slots are left as they are"
  reason="$reason; could not read which slot $component points at, so both slots were kept"
  keep_lock=true
}

# Prints the idle slot's version, image and replicas on one line, or nothing if any of them can't be read
candidate_state() {
  local v i r
  v="$(slot_version "$component" "$candidate" "$namespace" 2>/dev/null)" \
    && i="$(slot_image "$component" "$candidate" "$namespace" 2>/dev/null)" \
    && r="$(slot_replicas "$component" "$candidate" "$namespace" 2>/dev/null)" \
    && echo "$v $i $r"
  return 0
}

# Whether this run changed the idle slot. The version label alone can't tell: a rollback copy can carry the version
# being requested, and deploy-candidate.sh refuses bad input before it touches the slot. So the slot counts as this
# run's candidate when it carries the new version and differs from how it was before the deploy, or when either
# reading failed, so nothing is known to be the rollback copy.
candidate_is_ours() {
  local now
  [ "$(slot_version "$component" "$candidate" "$namespace" 2>/dev/null)" = "$version" ] || return 1
  now="$(candidate_state)"
  [ -z "$candidate_before" ] || [ -z "$now" ] || [ "$now" != "$candidate_before" ]
}

# Keeps a rejected slot's logs, then frees its resources. It holds the candidate, not the rollback copy.
# Returns 0 explicitly: a bare return in a trap handler returns the status from before the trap, and set -e
# would then end finish before it writes the result and removes the lock.
retire_candidate() {
  local logs="$out_dir/logs-$component-$candidate.txt" now
  # The slot was worked out at the start, and switch-slot.sh or rollback.sh could have been run by hand since
  if ! now="$(users_slot)"; then
    keep_both_slots
    return 0
  fi
  if [ "$now" = "$candidate" ]; then
    log "users are on $component-$candidate now, so it is left running"
    return 0
  fi
  { kubectl get pods -n "$namespace" -l "app.kubernetes.io/component=$component,slot=$candidate" -o wide
    kubectl logs -n "$namespace" -l "app.kubernetes.io/component=$component,slot=$candidate" --all-containers --prefix --tail=-1
  } > "$logs" 2>&1 || log "could not save every log of $component-$candidate, see $logs"
  kubectl scale deployment "$component-$candidate" -n "$namespace" --replicas=0 >/dev/null \
    || log "could not scale $component-$candidate to 0"
  log "saved $component-$candidate's logs to $logs and scaled it to 0"
}

# Runs on every exit. Users who were switched to an unconfirmed version go back, and a candidate that
# didn't finish its checks is retired so nobody switches to it by hand.
finish() {
  local code=$? now
  # A second signal (a cancelled workflow sends SIGINT, then SIGTERM) must not cut the rollback short
  trap '' INT TERM
  trap - EXIT
  # switch-slot.sh can fail after moving users. If the Service can't be read, users may be on either slot.
  if [ "$stage" = switching ]; then
    if ! now="$(users_slot)"; then
      stage=unknown
    elif [ "$now" = "$candidate" ]; then
      stage=switched
    fi
  fi
  if [ "$stage" = unknown ]; then
    keep_both_slots
  elif [ "$stage" = switched ]; then
    log "the new version wasn't confirmed while live, rolling back"
    if bash "$here/rollback.sh" "$component" "$namespace"; then
      result=rolled_back
      retire_candidate
    else
      result=error
      reason="$reason; the rollback failed too, check which slot $component points at"
      keep_lock=true
    fi
    code=1
  elif [ "$stage" = deploying ] || [ "$stage" = preview ] || [ "$stage" = switching ]; then
    # Only a slot this run changed is retired; otherwise it still holds the rollback copy
    if candidate_is_ours; then
      retire_candidate
    fi
  fi
  if [ "$have_lock" = true ]; then
    write_summary || log "could not write $summary_file"
    # This run cancelled any pending cleanup when it took the lock, so it starts the next one, which deletes the
    # test user's carts and sessions after a delay. Not while the lock stays: nothing changes production then.
    if [ "$keep_lock" != true ]; then
      bash "$here/cleanup-test-data.sh" "$namespace" \
        || log "could not start the test data cleanup; start it with scripts/release/cleanup-test-data.sh $namespace"
    fi
    # In a subshell, since the lock helpers end with fail (exit) when the API refuses them. The long
    # LOCK_SECONDS is meant for that one call only.
    # shellcheck disable=SC2030,SC2031
    if [ "$keep_lock" = true ]; then
      # Held for ten years, in effect until someone removes it: production may be on either slot, so
      # nothing should change it, not even a later release, before a person has checked it
      ( LOCK_SECONDS=315360000; acquire_lock "$namespace" "$LOCK_HOLDER" ) \
        || log "could not extend the lock; it expires in $LOCK_SECONDS s"
      log "the production lock stays, so nothing changes production before someone checks $component. Then: kubectl delete lease $LOCK_NAME -n $namespace"
    elif [ "$own_lock" = true ]; then
      ( release_lock "$namespace" "$LOCK_HOLDER" ) \
        || log "could not release the production lock; it expires on its own in $LOCK_SECONDS s, or: kubectl delete lease $LOCK_NAME -n $namespace"
    fi
  fi
  exit "$code"
}
trap finish EXIT
trap 'reason="interrupted"; exit 1' INT TERM

# Test traffic then the gate for one target. Exit 2 from either means nothing was measured,
# so the pair runs once more. Prints passed, failed or inconclusive.
check() {
  local target="$1" attempt rc
  for attempt in 1 2; do
    rc=0
    # A verdict from an earlier gate run must never be kept as this target's
    rm -f -- "$out_dir/gate-$component.json" "$out_dir/gate-$component-$target.json"
    # Renewed before each step that doesn't take the lock itself, so it can't expire under a long check
    acquire_lock "$namespace" "$LOCK_HOLDER" >&2
    bash "$here/synthetic-traffic.sh" "$component" "$namespace" "$target" "$seconds" >&2 || rc=$?
    if [ "$rc" -eq 0 ]; then
      acquire_lock "$namespace" "$LOCK_HOLDER" >&2
      bash "$here/slo-gate.sh" "$component" "$namespace" "$target" >&2 || rc=$?
      cp -f -- "$out_dir/gate-$component.json" "$out_dir/gate-$component-$target.json" 2>/dev/null || true
    fi
    case "$rc" in
      0) echo passed; return ;;
      2) [ "$attempt" = 2 ] || log "the $target check couldn't measure anything, running it once more" >&2 ;;
      *) echo failed; return ;;
    esac
  done
  echo inconclusive
}

# Nothing else changes production during the release. Held by someone else, this fails here, naming them,
# before anything has changed.
acquire_lock "$namespace" "$LOCK_HOLDER"
have_lock=true
# Cleared only once the lock is held, so a refused run can't remove a running release's results
rm -f -- "$summary_file" "$out_dir/gate-$component-preview.json" "$out_dir/gate-$component-live.json"
# A cleanup still waiting from an earlier run is cancelled; finish starts the next one. If that fails, the release
# goes ahead: the cleanup only deletes carts that haven't changed for 5 minutes, and every cart a running check is
# using changes on each of its journeys.
kubectl delete job release-test-cleanup -n "$namespace" --ignore-not-found >/dev/null \
  || log "could not cancel a pending test data cleanup (release-test-cleanup), going ahead"

live="$(active_slot "$component" "$namespace")" || stop "could not read the $component Service in $namespace"
[ "$live" = blue ] || [ "$live" = green ] || stop "$component in $namespace doesn't point at a slot"
live_version="$(slot_version "$component" "$live" "$namespace")" || stop "could not read $component-$live"
candidate="$(other_slot "$live")"

if [ "$live_version" = "$version" ] && [ "$(slot_image "$component" "$live" "$namespace")" = "$image" ]; then
  result=unchanged
  reason="$version is already live on $live"
  log "$reason, nothing to release"
  exit 0
fi

# Versions only move forward: going back is done with rollback.sh, or by reverting the change and releasing that.
# Versions end in their commit (1.3.0-495ed83). Only a commit that is in the live one's history is older and
# refused. When neither commit is in the other's history (live came from a branch main doesn't have yet, such
# as a dev commit production was set up with), the version has no commit, or the commits aren't in this
# checkout, the order can't be checked and the release goes ahead.
live_commit="${live_version##*-}"
new_commit="${version##*-}"
if [[ "$live_commit" =~ ^[0-9a-f]{7,40}$ && "$new_commit" =~ ^[0-9a-f]{7,40}$ ]]; then
  order=unknown
  if git -C "$here" rev-parse --verify --quiet "$live_commit^{commit}" >/dev/null 2>&1 \
    && git -C "$here" rev-parse --verify --quiet "$new_commit^{commit}" >/dev/null 2>&1; then
    # merge-base --is-ancestor exits 0 for yes, 1 for no and anything else for an error
    rc=0
    git -C "$here" merge-base --is-ancestor "$live_commit" "$new_commit" || rc=$?
    if [ "$rc" = 0 ]; then
      order=newer
    elif [ "$rc" = 1 ]; then
      rc=0
      git -C "$here" merge-base --is-ancestor "$new_commit" "$live_commit" || rc=$?
      if [ "$rc" = 0 ]; then order=older; elif [ "$rc" = 1 ]; then order=unrelated; fi
    fi
  fi
  case "$order" in
    newer) ;;
    older)
      result=refused
      stop "$version is older than the live $live_version. To go back, use rollback.sh, or revert the change and release that" ;;
    unrelated) log "can't check that $version comes after the live $live_version: neither commit is in the other's history, for example when the live one came from a branch main doesn't have yet" ;;
    *) log "can't check that $version comes after the live $live_version: their commits aren't in this checkout" ;;
  esac
fi

slot_ready "$component" "$live" "$namespace" \
  || stop "$component-$live, the live slot, has no ready pod. Fix that before releasing"

log "releasing $component $version: live is $live ($live_version), candidate goes to $candidate"

candidate_before="$(candidate_state)"
stage=deploying
if ! bash "$here/deploy-candidate.sh" "$component" "$image" "$version" "$namespace"; then
  result=rejected
  # Refused input leaves the idle slot untouched, and it still holds the rollback copy (finish checks the same)
  if ! candidate_is_ours; then
    reason="deploy-candidate.sh stopped before changing $candidate, see the error above"
  else
    reason="the candidate didn't become ready"
  fi
  exit 1
fi

stage=preview
preview_gate="$(check preview)"
if [ "$preview_gate" != passed ]; then
  result=rejected
  reason="the preview check $preview_gate, users stayed on $live"
  log "$reason"
  exit 1
fi

# switching until the Service is known to point at the candidate: switch-slot.sh can fail after the patch
stage=switching
reason="the switch didn't finish"
bash "$here/switch-slot.sh" "$component" "$namespace"
stage=switched
reason="the live check didn't finish"

live_gate="$(check live)"
if [ "$live_gate" != passed ]; then
  reason="the live check $live_gate after the switch"
  exit 1
fi

stage=finished
result=released
reason="passed before and after the switch; $live keeps $live_version for a rollback"
log "released $component $version on $candidate. $live keeps $live_version for a rollback"
