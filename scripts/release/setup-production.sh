#!/usr/bin/env bash
# Creates the production slots, Services and ingress if they don't exist yet.
# Safe to re-run: an existing slot keeps its image and version, so a live slot is never reset. Only the
# settings a release doesn't own (replicas, pull secret, tolerations, node spread) are brought to the manifests,
# and a slot scaled to 0 stays at 0.
# Usage: setup-production.sh <namespace> <image-tag>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 2 ] || fail "usage: setup-production.sh <namespace> <image-tag>"
namespace="$1"
tag="$2"
manifests="$(dirname "$0")/../../deploy/production"

# New slots start on one build's tag. On a moving tag such as :dev, any restart or reschedule could change the code
# without a release, and the idle slot would stop being a copy of the old version to roll back to.
# The pattern also keeps the tag a valid label value with nothing for sed to interpret.
[[ "$tag" =~ ^[A-Za-z0-9]([A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?$ ]] ||
  fail "image tag must be 1-63 letters, digits, '.', '_' or '-', starting and ending alphanumeric"
[[ "$tag" != dev && "$tag" != latest && "$tag" != SET-BY-DEPLOY ]] || fail "image tag '$tag' moves between builds; pass a commit or release tag"

# Rendered before any kubectl call, so a manifest the pattern misses changes nothing.
rendered="$(for manifest in "$manifests"/*.yaml; do
  sed -e "s/^\( *image: howl2go-[a-z]*\):SET-BY-DEPLOY\$/\1:$tag/" -e "s/^\( *version:\) SET-BY-DEPLOY\$/\1 \"$tag\"/" "$manifest"
  echo ---
done)"
# CRLF, a quoted image or a registry prefix would slip past the pattern and keep the placeholder.
# Whole-line matches, so a hardcoded tag that merely starts with this one (1.2.0-old for 1.2.0) is caught too.
# '.' is the only character the tag pattern allows that a regex treats specially.
re="${tag//./\\.}"
stray="$(grep -E '^ *(image|version):' <<<"$rendered" |
  grep -Ev -e "^ *image: howl2go-[a-z]+:$re\$" -e "^ *version: \"$re\"\$" || true)"
[ -z "$stray" ] || fail "manifest lines not rewritten to $tag: $stray"

# Before the first call to the cluster: the slot patches below restart pods a release may be measuring.
lock_production "$namespace"

# Read before anything changes, so a manifest that can't be parsed changes nothing. Client-side: nothing is created.
# The image and the version label are left out, so a release stays the only way a slot changes code.
declare -A settings replicas
for component in backend frontend; do
  for slot in blue green; do
    fields="$(kubectl create --dry-run=client -n "$namespace" -f "$manifests/$component-$slot.yaml" \
      -o jsonpath='{.spec.replicas}{"\n"}{.spec.template.spec.imagePullSecrets}{"\n"}{.spec.template.spec.tolerations}{"\n"}{.spec.template.spec.topologySpreadConstraints}{"\n"}')"
    mapfile -t field <<<"$fields"
    [[ "${field[0]}" =~ ^[0-9]+$ ]] || fail "$component-$slot.yaml has no replica count"
    # A list the manifest dropped is null, which removes it from the slot too.
    replicas[$component-$slot]="${field[0]}"
    settings[$component-$slot]="\"template\":{\"spec\":{\"imagePullSecrets\":${field[1]:-null},\"tolerations\":${field[2]:-null},\"topologySpreadConstraints\":${field[3]:-null}}}"
  done
done

# A slot created below runs $tag, not the version a Service annotation recorded for it, so rollback.sh or
# switch-slot.sh would move users onto this commit. Cleared before the create, so a rerun after a failed create
# finds them already gone. --ignore-not-found: on a blank namespace there is nothing to clear.
for component in backend frontend; do
  for slot in blue green; do
    # Assigned first: inside [ ], a failed get would read as a missing slot, and set -e wouldn't stop the script.
    deployment="$(kubectl get deployment "$component-$slot" -n "$namespace" --ignore-not-found -o name)"
    [ -z "$deployment" ] || continue
    for annotation in "$PREVIOUS_SLOT_ANNOTATION" "$CANDIDATE_SLOT_ANNOTATION"; do
      recorded="$(kubectl get service "$component" -n "$namespace" --ignore-not-found \
        -o jsonpath="{.metadata.annotations['$annotation']}")"
      [ "$recorded" = "$slot" ] || continue
      kubectl patch service "$component" -n "$namespace" \
        -p "{\"metadata\":{\"annotations\":{\"$annotation\":null}}}" >/dev/null
      log "cleared $annotation=$slot on $component: $component-$slot is created on $tag"
    done
  done
done

# kubectl exits 1 whenever something already exists, so its exit code can't tell a re-run from a failure.
# Accept only the lines we expect and fail on anything else, such as an unreachable cluster or a bad manifest.
# Warnings are expected too: kubectl's own, and those of the kubectl built into K3s, which logs
# time="..." level=warning on every call by a user who can't read /etc/rancher/k3s.
output="$(kubectl create --save-config -n "$namespace" -f - <<<"$rendered" 2>&1)" || true

unexpected="$(echo "$output" | grep -v ' created$' | grep -v 'AlreadyExists' | grep -v -E '^(Warning:|time="[^"]*" level=warning )' | grep -v '^$' || true)"
[ -z "$unexpected" ] || fail "$unexpected"

created="$(echo "$output" | grep -c ' created$' || true)"
existing="$(echo "$output" | grep -c 'AlreadyExists' || true)"

# A slot that already existed keeps the shape it was created with. A merge patch replaces each list whole,
# so the slot ends up with exactly the manifest's entries. A slot that already matches isn't restarted.
updated=0
for name in "${!settings[@]}"; do
  # A slot at 0 replicas was scaled down on purpose, for example a rejected candidate. Raising it would make it
  # ready again, and switch-slot.sh would then move users onto it. Running slots still get the manifest's count.
  current="$(kubectl get deployment "$name" -n "$namespace" -o jsonpath='{.spec.replicas}')"
  count=""
  [ "$current" = 0 ] || count="\"replicas\":${replicas[$name]},"
  result="$(kubectl patch deployment "$name" -n "$namespace" --type merge -p "{\"spec\":{$count${settings[$name]}}}")"
  [[ "$result" == *"(no change)"* ]] || updated=$((updated + 1))
done
log "$created created, $existing already existed, $updated updated"
