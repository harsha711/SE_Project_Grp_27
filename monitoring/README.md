# Monitoring

Prometheus, Grafana and Alertmanager, installed from the kube-prometheus-stack Helm chart.

- Prometheus collects and stores metrics. It keeps 7 days of data, up to 4 GB, on a 5 GB volume.
- Grafana shows the metrics as dashboards.
- Alertmanager receives alerts from Prometheus and routes them.

The settings are in `helm/values.yaml`. The chart version is pinned in `install.sh`.

## Install or upgrade

Needs `kubectl` and `helm`, with `kubectl` pointing at the cluster.

    monitoring/install.sh

The same command does both, so it's safe to re-run. Helm's revision number goes up on every run, even when nothing changed.

The Grafana password is generated on the first run and stored in the `grafana-admin` Secret. It isn't in the repo. Re-running keeps the same password.

## Open the UIs

Run each one in its own terminal:

    kubectl port-forward -n monitoring svc/monitoring-grafana 3001:80
    kubectl port-forward -n monitoring svc/monitoring-kube-prometheus-prometheus 9090:9090
    kubectl port-forward -n monitoring svc/monitoring-kube-prometheus-alertmanager 9093:9093

| UI           | URL                   |
| ------------ | --------------------- |
| Grafana      | http://localhost:3001 |
| Prometheus   | http://localhost:9090 |
| Alertmanager | http://localhost:9093 |

Log in to Grafana as `admin`. To get the password:

    kubectl get secret grafana-admin -n monitoring -o jsonpath='{.data.admin-password}' | base64 -d; echo

The password commands Helm prints after an install don't apply here, because they look for a different Secret.

## Check it's working

    kubectl get pods -n monitoring

All pods should be `Running`. In Prometheus, every target on the Status > Target health page should be up.

The `Watchdog` alert is always firing. It's there to show that alerting works.

## Uninstall

    helm uninstall monitoring -n monitoring

This leaves the Prometheus volume, the `grafana-admin` Secret and the chart's CRDs in place, so a later install keeps the old data and password. To delete the stored metrics and the password as well:

    kubectl delete pvc -n monitoring -l app.kubernetes.io/name=prometheus
    kubectl delete secret grafana-admin -n monitoring
