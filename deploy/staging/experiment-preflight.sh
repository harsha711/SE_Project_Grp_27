#!/usr/bin/env bash
# Shared read-only checks, also run before Ansible changes an existing platform.
set -euo pipefail
validate_experiment_deployment() {
  # A standard redeploy must never silently reconfigure a dedicated experiment VM.
  owner="$(kubectl get namespace staging --ignore-not-found -o 'jsonpath={.metadata.annotations.howl2go\.dev/experiment-cluster}')"
  if [[ "$mode" == standard && -n "$owner" ]]; then
    echo 'This namespace belongs to an experiment deployment; select experiment mode' >&2
    exit 2
  fi
  if [[ "$mode" == experiment ]]; then
    actual="$(kubectl get namespace kube-system -o 'jsonpath={.metadata.uid}')"
    [[ "$actual" == "$EXPECTED_CLUSTER_UID" ]] || { echo 'Cluster identity mismatch' >&2; exit 2; }
    [[ -z "$owner" || "$owner" == "$actual" ]] || { echo 'Experiment namespace ownership mismatch' >&2; exit 2; }
    production="$(kubectl get pods -n production --ignore-not-found -l app.kubernetes.io/name=howl2go -o 'jsonpath={.items[*].metadata.uid}')"
    [[ -z "$production" ]] || { echo 'Experiment VM must not host production' >&2; exit 2; }
    existing="$(kubectl get secret backend-secrets -n staging --ignore-not-found -o name)"
    if [[ -z "$owner" ]]; then
      backend="$(kubectl get deployment backend -n staging --ignore-not-found -o name)"
      seed="$(kubectl get job seed-fastfood -n staging --ignore-not-found -o name)"
      [[ -z "$existing" && -z "$backend" && -z "$seed" ]] || { echo 'Refusing to adopt or repoint an existing staging deployment' >&2; exit 2; }
    elif [[ -n "$existing" ]]; then
      uri="$(kubectl get secret backend-secrets -n staging -o 'jsonpath={.data.MONGODB_URI}' | openssl base64 -d -A)"
      [[ "$uri" == mongodb://mongo:27017/howl2go-staging ]] || { echo 'Experiment database configuration mismatch' >&2; exit 2; }
    fi
  fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  [[ "${DEDICATED_EXPERIMENT_VM:-}" == true ]] || { echo 'Dedicated experiment acknowledgement required' >&2; exit 2; }
  mode=experiment
  EXPECTED_CLUSTER_UID="${EXPECTED_CLUSTER_UID:-$(kubectl get namespace kube-system -o 'jsonpath={.metadata.uid}')}"
  [[ "$EXPECTED_CLUSTER_UID" =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ ]] || { echo 'Invalid cluster identity' >&2; exit 2; }
  validate_experiment_deployment
fi
