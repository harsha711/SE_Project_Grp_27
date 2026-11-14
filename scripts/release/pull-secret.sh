#!/usr/bin/env bash
# Creates or updates the Secret the slots use to pull release images from a private registry.
# Usage: REGISTRY_USER=<user> REGISTRY_TOKEN=<token> pull-secret.sh <namespace> [registry]
# The token only needs read access to the packages (read:packages on GHCR). It's taken from the
# environment and sent to kubectl on stdin, so it never shows up in process arguments or logs.
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

(( $# >= 1 && $# <= 2 )) || fail "usage: REGISTRY_USER=<user> REGISTRY_TOKEN=<token> pull-secret.sh <namespace> [registry]"
namespace="$1"
registry="${2:-ghcr.io}"
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace must be a valid name, got '$namespace'"
[[ "$registry" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]+)?$ ]] || fail "registry must be a host name like ghcr.io, got '$registry'"
[[ -n "${REGISTRY_USER:-}" && -n "${REGISTRY_TOKEN:-}" ]] || fail "set REGISTRY_USER and REGISTRY_TOKEN"
[[ "$REGISTRY_USER" =~ ^[A-Za-z0-9._-]+$ ]] || fail "REGISTRY_USER must be a user name"
kubectl get namespace "$namespace" >/dev/null || fail "namespace $namespace not found"

# printf is a shell builtin, so the token stays out of any command line
auth="$(printf '%s:%s' "$REGISTRY_USER" "$REGISTRY_TOKEN" | base64 | tr -d '\n')"
config="$(printf '{"auths":{"%s":{"auth":"%s"}}}' "$registry" "$auth" | base64 | tr -d '\n')"
# Server-side apply, so the token isn't copied into a last-applied annotation. --force-conflicts
# takes over a Secret first made with kubectl create.
printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: %s\n  namespace: %s\ntype: kubernetes.io/dockerconfigjson\ndata:\n  .dockerconfigjson: %s\n' \
  "$PULL_SECRET" "$namespace" "$config" | kubectl apply --server-side --force-conflicts --field-manager=pull-secret -f - >/dev/null
log "$PULL_SECRET in $namespace now has the login for $registry"
