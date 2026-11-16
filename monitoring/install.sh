#!/usr/bin/env bash
# Installs or upgrades the monitoring stack. Safe to re-run.
# Usage: [GRAFANA_ADMIN_PASSWORD=...] monitoring/install.sh
set -euo pipefail

namespace=monitoring
chart_version="92.21.1"
here="$(dirname "$0")"

# Set GRAFANA_ADMIN_PASSWORD to keep the same Grafana login on every cluster. Without it, one is generated once.
password=""
if [ -n "${GRAFANA_ADMIN_PASSWORD+set}" ]; then
  password="$GRAFANA_ADMIN_PASSWORD"
  # helm and kubectl don't need it in their environment
  unset GRAFANA_ADMIN_PASSWORD
  # Letters and digits only: Grafana expands ${...} and $__env{...} inside the value. Checked in the C locale,
  # since in others, such as en_US.UTF-8, the range A-Z also matches accented letters.
  if ! ( LC_ALL=C; [[ "$password" =~ ^[A-Za-z0-9]{12,}$ ]] ); then
    echo "ERROR: GRAFANA_ADMIN_PASSWORD must be at least 12 letters and digits, with no spaces or line endings." >&2
    exit 1
  fi
fi

# K3s allows one HelmChartConfig for Traefik, and applying ours replaces whatever is there.
# Stops if one exists without our label. A failed lookup stops the script too (set -e),
# so an API error is never taken to mean "no config".
check_traefik_config() {
  local found owner
  found="$(kubectl get helmchartconfig traefik -n kube-system -o name --ignore-not-found)"
  [ -n "$found" ] || return 0
  owner="$(kubectl get helmchartconfig traefik -n kube-system -o jsonpath='{.metadata.labels.app\.kubernetes\.io/part-of}')"
  if [ "$owner" != "howl2go-monitoring" ]; then
    echo "ERROR: kube-system/traefik HelmChartConfig exists without the howl2go-monitoring label." >&2
    echo "If an older install.sh created it, label it with the command below. Otherwise merge its settings" >&2
    echo "into monitoring/traefik-metrics.yaml first, then label it:" >&2
    echo "  kubectl label helmchartconfig traefik -n kube-system app.kubernetes.io/part-of=howl2go-monitoring" >&2
    exit 1
  fi
}

check_traefik_config

kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

# The Grafana password is never written to a file or printed. It reaches base64 and kubectl only through
# stdin, so it never appears in a process's arguments, and base64 makes any character safe in the YAML.
grafana_secret() {
  printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: grafana-admin\n  namespace: %s\ntype: Opaque\ndata:\n  admin-user: YWRtaW4=\n  admin-password: %s\n' \
    "$namespace" "$encoded"
}
written=false
found="$(kubectl get secret grafana-admin -n "$namespace" -o name --ignore-not-found)"
if [ -z "$found" ]; then
  [ -n "$password" ] || password="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  encoded="$(printf '%s' "$password" | base64 | tr -d '\n')"
  grafana_secret | kubectl create -f - >/dev/null
  echo "created grafana-admin secret"
  written=true
elif [ -n "$password" ]; then
  encoded="$(printf '%s' "$password" | base64 | tr -d '\n')"
  # Read into a variable first: a failed lookup inside an if test wouldn't stop the script
  current="$(kubectl get secret grafana-admin -n "$namespace" -o jsonpath='{.data.admin-password}')"
  if [ "$current" != "$encoded" ]; then
    grafana_secret | kubectl replace -f - >/dev/null
    echo "updated grafana-admin secret"
    written=true
  fi
fi
# Grafana has no volume, so it rebuilds its admin login from the Secret each time it starts.
# Restarted straight away, so a run that stops later still leaves the new login in place.
grafana=""
if [ "$written" = true ]; then
  grafana="$(kubectl get deployment monitoring-grafana -n "$namespace" -o name --ignore-not-found)"
fi
if [ -n "$grafana" ]; then
  kubectl rollout restart deployment/monitoring-grafana -n "$namespace" >/dev/null
  kubectl rollout status deployment/monitoring-grafana -n "$namespace" --timeout 5m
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
# Grafana's sidecar loads every ConfigMap with the grafana_dashboard label as a dashboard.
# File names become ConfigMap names, so keep them lowercase with dashes.
for file in "$here"/dashboards/*.json; do
  kubectl create configmap "dashboard-$(basename "$file" .json)" -n "$namespace" --from-file="$file" \
    --dry-run=client -o yaml \
    | kubectl label --local -f - grafana_dashboard=1 app.kubernetes.io/part-of=howl2go-monitoring -o yaml \
    | kubectl apply -f -
done
# Checked again, since the Helm install above can take minutes
check_traefik_config
kubectl apply -f "$here/traefik-metrics.yaml"

kubectl get pods -n "$namespace"
