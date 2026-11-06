#!/usr/bin/env bash
# Creates the production slots, Services and ingress if they don't exist yet.
# Safe to re-run: anything that already exists is left alone, so a live slot is never reset.
# Usage: setup-production.sh <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 1 ] || fail "usage: setup-production.sh <namespace>"
namespace="$1"
manifests="$(dirname "$0")/../../deploy/production"

output="$(kubectl create --save-config -n "$namespace" -f "$manifests" 2>&1)" || true

errors="$(echo "$output" | grep '^Error' | grep -v 'AlreadyExists' || true)"
[ -z "$errors" ] || fail "$errors"

created="$(echo "$output" | grep -c ' created$' || true)"
existing="$(echo "$output" | grep -c 'AlreadyExists' || true)"
log "$created created, $existing already existed"
