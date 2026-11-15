#!/usr/bin/env bash
# Deploys staging to the cluster kubectl points at. Safe to re-run.
# Optional: GROQ_API_KEY in the environment is stored in backend-secrets on the first run.
set -euo pipefail
cd "$(dirname "$0")"
ns=staging
repo="$(git rev-parse --show-toplevel 2>/dev/null || (cd ../.. && pwd))"

kubectl apply -f ../namespaces.yaml

# Generated once, then left alone so re-runs don't log everyone out
existing_secret="$(kubectl get secret backend-secrets -n "$ns" --ignore-not-found -o name)"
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
  "stringData": {"MONGODB_URI": "mongodb://mongo:27017/howl2go"},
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

kubectl apply -n "$ns" -f .
kubectl rollout status deployment/mongo -n "$ns" --timeout=180s

# Seed once. Delete the Job to reload the menu.
seed_job="$(kubectl get job seed-fastfood -n "$ns" --ignore-not-found -o name)"
if [[ -z "$seed_job" ]]; then
  kubectl create -n "$ns" -f seed/seed-job.yaml
fi
seed_failed="$(kubectl get job seed-fastfood -n "$ns" -o 'jsonpath={.status.conditions[?(@.type=="Failed")].status}')"
if [[ "$seed_failed" == True ]]; then
  echo 'Seed Job failed. Inspect: kubectl logs job/seed-fastfood -n staging' >&2
  echo 'After fixing the cause, run: kubectl delete job/seed-fastfood -n staging && deploy/staging/deploy.sh' >&2
  exit 1
fi
kubectl wait --for=condition=complete job/seed-fastfood -n "$ns" --timeout=180s

kubectl rollout status deployment/backend -n "$ns" --timeout=180s
kubectl rollout status deployment/frontend -n "$ns" --timeout=180s
