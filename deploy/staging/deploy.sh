#!/usr/bin/env bash
# Deploys staging to the cluster kubectl points at. Safe to re-run.
# Optional: GROQ_API_KEY in the environment is stored in backend-secrets on the first run.
set -euo pipefail
cd "$(dirname "$0")"
ns=staging
repo="$(git rev-parse --show-toplevel 2>/dev/null || (cd ../.. && pwd))"

kubectl apply -f ../namespaces.yaml

# Generated once, then left alone so re-runs don't log everyone out
if ! kubectl get secret backend-secrets -n "$ns" >/dev/null 2>&1; then
  kubectl create secret generic backend-secrets -n "$ns" \
    --from-literal=MONGODB_URI=mongodb://mongo:27017/howl2go \
    --from-literal=JWT_SECRET="$(openssl rand -hex 32)" \
    --from-literal=JWT_REFRESH_SECRET="$(openssl rand -hex 32)" \
    --from-literal=SESSION_SECRET="$(openssl rand -hex 32)" \
    --from-literal=GROQ_API_KEY="${GROQ_API_KEY:-}"
fi

kubectl create configmap fastfood-data -n "$ns" \
  --from-file="$repo/app/data/fast-food/FastFoodNutritionMenuV3.csv" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -n "$ns" -f .
kubectl rollout status deployment/mongo -n "$ns" --timeout=180s

# Seed once. Delete the Job to reload the menu.
if ! kubectl get job seed-fastfood -n "$ns" >/dev/null 2>&1; then
  kubectl create -n "$ns" -f seed/seed-job.yaml
fi
kubectl wait --for=condition=complete job/seed-fastfood -n "$ns" --timeout=180s

kubectl rollout status deployment/backend -n "$ns" --timeout=180s
kubectl rollout status deployment/frontend -n "$ns" --timeout=180s
