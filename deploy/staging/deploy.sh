#!/usr/bin/env bash
# Deploys staging to the cluster kubectl points at. Safe to re-run.
# Optional: GROQ_API_KEY in the environment is stored in backend-secrets on the first run.
# Required: IMAGE_TAG, the image tag and version label for the app and seed, such as the commit SHA.
set -euo pipefail
cd "$(dirname "$0")"
ns=staging
tag="${IMAGE_TAG:-}"
# A tag that names one build, so a restart can't pick up different code and the version label says what runs.
if [[ -z "$tag" || "$tag" == dev || "$tag" == latest || "$tag" == SET-BY-DEPLOY ]]; then
  echo "Set IMAGE_TAG to the build to deploy, such as the commit SHA; '${tag}' doesn't name one build" >&2
  exit 2
fi
# Also a valid label value, and leaves nothing for sed to interpret. Quoted below so 1234567 stays a string.
if [[ ! "$tag" =~ ^[A-Za-z0-9]([A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?$ ]]; then
  echo "IMAGE_TAG must be 1-63 letters, digits, '.', '_' or '-', starting and ending alphanumeric" >&2
  exit 2
fi
mode="${STAGING_DEPLOYMENT_MODE:-standard}"
if [[ "$mode" != standard && "$mode" != experiment ]]; then
  echo 'STAGING_DEPLOYMENT_MODE must be standard or experiment' >&2
  exit 2
fi
if [[ "$mode" == experiment ]] && { [[ "${DEDICATED_EXPERIMENT_VM:-}" != true ]] ||
   ! [[ "${EXPECTED_CLUSTER_UID:-}" =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ ]]; }; then
  echo 'Experiment mode requires a dedicated VM acknowledgement and EXPECTED_CLUSTER_UID' >&2
  exit 2
fi
database=howl2go
[[ "$mode" != experiment ]] || database=howl2go-staging

# The manifests carry a placeholder tag; rewriting it on every run keeps a re-run on the tag it was given.
render() {
  local out
  out="$(sed -e "s/^\( *image: howl2go-[a-z]*\):SET-BY-DEPLOY\$/\1:$tag/" -e "s/^\( *version:\) SET-BY-DEPLOY\$/\1 \"$tag\"/" "$1")"
  # CRLF, a quoted image or a registry prefix slips past the pattern and would deploy an image that doesn't exist.
  if grep -q SET-BY-DEPLOY <<<"$out" || grep 'image:.*howl2go-' <<<"$out" | grep -qv ":${tag//./\\.}\$"; then
    echo "$1: an image line wasn't rewritten to :$tag" >&2
    return 1
  fi
  if [[ "$mode" == experiment && "$1" == backend.yaml ]]; then
    # The explicit value is also checked by the experiment runtime guards.
    [[ "$out" == *$'\n          env:\n'* ]] || { echo 'backend env anchor missing' >&2; return 1; }
    local env_block=$'          env:\n            - name: MONGODB_URI\n              value: mongodb://mongo:27017/howl2go-staging'
    out="${out/          env:/$env_block}"
  fi
  if [[ "$mode" == experiment && "$1" == seed/seed-job.yaml ]]; then
    [[ "$out" == *$'\n          envFrom:\n'* ]] || { echo 'seed env anchor missing' >&2; return 1; }
    local seed_env=$'          env:\n            - name: MONGODB_URI\n              value: mongodb://mongo:27017/howl2go-staging\n          envFrom:'
    out="${out/          envFrom:/$seed_env}"
  fi
  printf '%s\n' "$out"
}
# Rendered before any kubectl call, so a manifest the pattern misses changes nothing.
app_manifests="$(for manifest in *.yaml; do render "$manifest" || exit 1; echo ---; done)"
seed_manifest="$(render seed/seed-job.yaml)"
repo="$(git rev-parse --show-toplevel 2>/dev/null || (cd ../.. && pwd))"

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

kubectl apply -f ../namespaces.yaml
if [[ "$mode" == experiment && -z "$owner" ]]; then
  kubectl annotate namespace staging "howl2go.dev/experiment-cluster=$EXPECTED_CLUSTER_UID"
fi

# Generated once, then left alone so re-runs don't log everyone out
if [[ "$mode" == experiment ]]; then
  # Keep the validated absence/existence; a concurrent create must fail, not be adopted.
  existing_secret="$existing"
else
  existing_secret="$(kubectl get secret backend-secrets -n "$ns" --ignore-not-found -o name)"
fi
if [[ -z "$existing_secret" ]]; then
  jwt_secret="$(openssl rand -hex 32 | tr -d '\n' | openssl base64 -A)"
  refresh_secret="$(openssl rand -hex 32 | tr -d '\n' | openssl base64 -A)"
  session_secret="$(openssl rand -hex 32 | tr -d '\n' | openssl base64 -A)"
  groq_key="$(printf '%s' "${GROQ_API_KEY:-}" | openssl base64 -A)"
  # Base64 keeps arbitrary key contents out of JSON syntax and process arguments.
  kubectl create -n "$ns" -f - <<EOF
{
  "apiVersion": "v1", "kind": "Secret",
  "metadata": {"name": "backend-secrets"},
  "type": "Opaque",
  "stringData": {"MONGODB_URI": "mongodb://mongo:27017/$database"},
  "data": {
    "JWT_SECRET": "$jwt_secret",
    "JWT_REFRESH_SECRET": "$refresh_secret",
    "SESSION_SECRET": "$session_secret",
    "GROQ_API_KEY": "$groq_key"
  }
}
EOF
fi
# Outside the create branch so Secrets made by older runs get the labels too; a repeat is a no-op.
kubectl label secret backend-secrets -n "$ns" --overwrite \
  app.kubernetes.io/name=howl2go app.kubernetes.io/component=backend

kubectl create configmap fastfood-data -n "$ns" \
  --from-file="$repo/app/data/fast-food/FastFoodNutritionMenuV3.csv" \
  --dry-run=client -o yaml |
  kubectl label --local -f - -o yaml app.kubernetes.io/name=howl2go app.kubernetes.io/component=seed |
  kubectl apply -f -

printf '%s\n' "$app_manifests" | kubectl apply -n "$ns" -f -
kubectl rollout status deployment/mongo -n "$ns" --timeout=180s

# Seed once. Delete the Job to reload the menu.
seed_job="$(kubectl get job seed-fastfood -n "$ns" --ignore-not-found -o name)"
if [[ -z "$seed_job" ]]; then
  printf '%s\n' "$seed_manifest" | kubectl create -n "$ns" -f -
fi
seed_failed="$(kubectl get job seed-fastfood -n "$ns" -o 'jsonpath={.status.conditions[?(@.type=="Failed")].status}')"
if [[ "$seed_failed" == True ]]; then
  echo 'Seed Job failed. Inspect: kubectl logs job/seed-fastfood -n staging' >&2
  echo "After fixing the cause, run: kubectl delete job/seed-fastfood -n staging && IMAGE_TAG=$tag deploy/staging/deploy.sh" >&2
  exit 1
fi
kubectl wait --for=condition=complete job/seed-fastfood -n "$ns" --timeout=180s

kubectl rollout status deployment/backend -n "$ns" --timeout=180s
kubectl rollout status deployment/frontend -n "$ns" --timeout=180s
