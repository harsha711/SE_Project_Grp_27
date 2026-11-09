#!/usr/bin/env bash
# Installs or upgrades the monitoring stack. Safe to re-run.
# Usage: monitoring/install.sh
set -euo pipefail

namespace=monitoring
chart_version="92.21.1"
here="$(dirname "$0")"

# K3s allows one HelmChartConfig for Traefik, and applying ours replaces whatever is there.
# Stops if one exists that this script didn't create. A failed lookup stops the script too (set -e),
# so an API error is never taken to mean "no config".
check_traefik_config() {
  local found owner
  found="$(kubectl get helmchartconfig traefik -n kube-system -o name --ignore-not-found)"
  [ -n "$found" ] || return 0
  owner="$(kubectl get helmchartconfig traefik -n kube-system -o jsonpath='{.metadata.labels.app\.kubernetes\.io/part-of}')"
  if [ "$owner" != "howl2go-monitoring" ]; then
    echo "ERROR: kube-system/traefik HelmChartConfig already exists and wasn't created by this script." >&2
    echo "Merge its settings into monitoring/traefik-metrics.yaml, then run:" >&2
    echo "  kubectl label helmchartconfig traefik -n kube-system app.kubernetes.io/part-of=howl2go-monitoring" >&2
    exit 1
  fi
}

check_traefik_config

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
# Checked again, since the Helm install above can take minutes
check_traefik_config
kubectl apply -f "$here/traefik-metrics.yaml"

kubectl get pods -n "$namespace"
