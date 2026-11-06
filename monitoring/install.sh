#!/usr/bin/env bash
# Installs or upgrades the monitoring stack. Safe to re-run.
# Usage: monitoring/install.sh
set -euo pipefail

namespace=monitoring
chart_version="92.21.1"
here="$(dirname "$0")"

kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

# The Grafana password is generated once and never written to a file or printed
if ! kubectl get secret grafana-admin -n "$namespace" >/dev/null 2>&1; then
  password="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  kubectl create secret generic grafana-admin -n "$namespace" \
    --from-literal=admin-user=admin \
    --from-literal=admin-password="$password" >/dev/null
  echo "created grafana-admin secret"
fi

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update >/dev/null
helm repo update prometheus-community >/dev/null

helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
  --namespace "$namespace" \
  --version "$chart_version" \
  --values "$here/helm/values.yaml" \
  --wait --timeout 10m

kubectl apply -f "$here/podmonitors/"
kubectl apply -f "$here/rules/"
kubectl apply -f "$here/traefik-metrics.yaml"

kubectl get pods -n "$namespace"
