#!/usr/bin/env bash
# Creates the production slots, Services and ingress if they don't exist yet.
# Safe to re-run: anything that already exists is left alone, so a live slot is never reset.
# Usage: setup-production.sh <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 1 ] || fail "usage: setup-production.sh <namespace>"
namespace="$1"
manifests="$(dirname "$0")/../../deploy/production"

# kubectl exits 1 whenever something already exists, so its exit code can't tell a re-run from a failure.
# Accept only the lines we expect and fail on anything else, such as an unreachable cluster or a bad manifest.
# Warnings are expected too: kubectl's own, and those of the kubectl built into K3s, which logs
# time="..." level=warning on every call by a user who can't read /etc/rancher/k3s.
output="$(kubectl create --save-config -n "$namespace" -f "$manifests" 2>&1)" || true

unexpected="$(echo "$output" | grep -v ' created$' | grep -v 'AlreadyExists' | grep -v -E '^(Warning:|time="[^"]*" level=warning )' | grep -v '^$' || true)"
[ -z "$unexpected" ] || fail "$unexpected"

created="$(echo "$output" | grep -c ' created$' || true)"
existing="$(echo "$output" | grep -c 'AlreadyExists' || true)"
log "$created created, $existing already existed"
