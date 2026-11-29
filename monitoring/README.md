# Monitoring

Prometheus, Grafana and Alertmanager, installed from the kube-prometheus-stack Helm chart.

- Prometheus collects and stores metrics. It keeps 7 days of data, up to 4 GB, on a 5 GB volume.
- Grafana shows the metrics as dashboards.
- Alertmanager receives alerts from Prometheus and routes them.

The settings are in `helm/values.yaml`. The chart version is pinned in `install.sh`.

## Staging release-check results

The release job streams k6 measurements and publishes the staging SLI verdict,
request count, error ratio and p95. The publisher queries Prometheus to verify
those values arrived. A publication failure leaves a warning and receipt; it
cannot change a failed gate into a pass. Results carry the release, version,
check, run and execution labels. Credentials and request bodies are excluded.

The installer applies `prometheus-trusted-ingress` before enabling the internal
remote-write receiver. It permits TCP 9090 from the monitoring namespace and
exact cluster-node InternalIP addresses. On this K3s IPv4 VXLAN setup, it also
allows each node's reserved Flannel subnet-base address as a single `/32`,
because cross-node host traffic is masqueraded to that address. It validates
the node's private `/24` pod subnet and never allows that whole pod range.
Monitoring also retains port 8080 for the config reloader scrape. Application
and preview pods are not
allowed to read or write Prometheus. K3s network-policy enforcement must be
active. The Ansible role reconciles the allowlist on every run; after a manual
node change, rerun the installer to remove departed addresses. This trusts the
monitoring namespace and cluster nodes, not arbitrary application pods.

The dashboard shows SLI measurements, completeness and verdict history. Missing
results stay absent. It has no fault annotations or recovery panels because the
current release check does not produce them. Enabling the receiver restarts
Prometheus; use the Ansible production lock or install between releases with no
active gate. Two-node validation is recorded in the
[acceptance report](../docs/evidence/staging-checks/2026-11-20-two-node-acceptance.md).

## Install or upgrade

Needs `kubectl` and `helm`, with `kubectl` pointing at the cluster, and the Grafana admin password (below).

    GRAFANA_ADMIN_PASSWORD="$(cat /path/outside/the/repo)" monitoring/install.sh

The same command does both, so it's safe to re-run. Helm's revision number goes up on every run, even when nothing changed.

The Grafana admin password is stored in the `grafana-admin` Secret, never in the repo. The Ansible playbook takes it from its vault file or from `GRAFANA_ADMIN_PASSWORD` ([Secrets in Ansible Vault](../deploy/ansible/README.md#secrets-in-ansible-vault)). The script requires it in `GRAFANA_ADMIN_PASSWORD` and refuses to run without it, before changing anything, so every cluster has the same known login.

Any password of 12 or more letters and digits works, for example one from a password manager or `openssl rand -hex 16`. Other characters are refused, because Grafana reads `${...}` in a password as a variable. Keep it outside the repo, in a password manager or in a file only you can read (`chmod 600`), and pass it in the environment as above, never as an argument to another command. `monitoring/tests/install.test.sh` tests this against a fake `kubectl` and `helm`, so it needs no cluster.

If the Secret holds a different password, the script updates it and restarts Grafana, so the new password works straight away. Grafana keeps no data of its own (dashboards come from this folder), so the restart loses nothing. If a run stops right after printing `updated grafana-admin secret`, restart Grafana by hand with `kubectl rollout restart deployment/monitoring-grafana -n monitoring`, since the next run sees the same password and skips the restart.

## What gets scraped

| Target                            | What it gives us                                 | Set up by                 |
| --------------------------------- | ------------------------------------------------ | ------------------------- |
| Backend pods in production (and staging, once it exists) | Request duration and counts per route, Node.js runtime | `podmonitors/backend.yaml` |
| Traefik                           | Requests and duration per Service, used for the frontend, which has no `/metrics` | `podmonitors/traefik.yaml` |
| kube-state-metrics, node-exporter | Pod state (with each pod's component, slot and version labels) and node CPU, memory and disk | The chart                 |

Backend series get `component`, `slot` and `version` labels from the pod, so each slot and version can be queried on its own. `namespace` tells staging and production apart.

Traefik doesn't know about slots. Its `service` label shows `production-frontend-3000@kubernetes` for live traffic and `production-frontend-preview-3000@kubernetes` for the candidate.

Both PodMonitors have a `sampleLimit` of 2000. A scrape over the limit is rejected and the target shows as down, with `sample limit exceeded` as the error, so a metrics mistake can't overload Prometheus. A backend pod returns about 100 samples today, and that grows with each route and status code it serves.

`traefik-metrics.yaml` adds latency buckets to Traefik, because the default has nothing between 0.3s and 1.2s. It also runs 2 Traefik replicas on different nodes, replaced 30 s after their node is lost. The Ansible playbook (`deploy/ansible`) is the file's only writer: it puts it in K3s's manifests directory and restores the cluster's copy on every run, so a change made in the cluster doesn't last. `install.sh` doesn't apply it. K3s allows one HelmChartConfig for its Traefik chart, so any other Traefik settings have to go in this file. On a cluster the playbook didn't build, apply it once by hand with `kubectl apply -f monitoring/traefik-metrics.yaml`.

Changing `traefik-metrics.yaml` restarts Traefik, and a few requests can fail during the restart. Don't change it during a release. A playbook run that finds the file unchanged doesn't restart Traefik.

## SLIs and SLOs

`rules/sli.rules.yaml` turns the scraped metrics into request rate, error ratio and p95 latency. `SLO.md` explains the targets, the baselines and how to check the rules. `slo-thresholds.conf` holds the same targets for the release gate.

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

## Dashboards

`install.sh` loads the files in `dashboards/` into Grafana as ConfigMaps with the `grafana_dashboard` label, which Grafana picks up on its own. In Grafana they are under Dashboards, with the `howl2go` tag.

- **HOWL2GO service overview**: request rate, error ratio and p95 latency for the backend's core routes, p95 for the password routes, and the same for the frontend, in the namespace picked at the top. The dashed lines are the SLO limits.
- **HOWL2GO blue/green releases** (production only): which slot each Service sends requests to, the version and ready pods in each slot, when the live slot changed, and the two slots side by side.

The panels use the 5-minute rates from `rules/sli.rules.yaml`, so a change takes up to 5 minutes to show fully. Frontend panels compare the live and preview Services, because Traefik counts requests per Service, not per slot. The live slot comes from the pods behind each stable Service, and the version per slot from the pods' labels, which kube-state-metrics exports (`helm/values.yaml`).

The SLO lines are written into the dashboard files. If `slo-thresholds.conf` changes, update the dashboards too. To change a dashboard, edit the file in `dashboards/` and re-run `install.sh`. To copy changes made in Grafana, use Export as JSON with sharing externally turned off, since a shared export points at a data source the files can't fill in. When a file is renamed or removed, delete its old `dashboard-<name>` ConfigMap, or Grafana keeps showing it.

## Check it's working

    kubectl get pods -n monitoring

All pods should be `Running`. In Prometheus, every target on the Status > Target health page should be up.

The `Watchdog` alert is always firing. It's there to show that alerting works.

## Alerts

`rules/alerts.rules.yaml` holds our alerts. They aren't sent anywhere yet: Alertmanager keeps the chart's default receiver, which drops them. They show in Prometheus under Alerts and in Alertmanager (see [Open the UIs](#open-the-uis)).

| Alert | Fires when | After |
| ----- | ---------- | ----- |
| `BackendErrorRatioHigh` | Over 1% of core backend requests return 5xx | 5 min |
| `BackendLatencyHigh` | Core backend p95 is over 300 ms | 5 min |
| `BackendAuthLatencyHigh` | The password routes' p95 is over 1 s | 5 min |
| `FrontendErrorRatioHigh` | Over 1% of frontend requests return 5xx | 5 min |
| `FrontendLatencyHigh` | Frontend p95 is over 500 ms | 5 min |
| `BackendTargetDown` | A backend pod exists but Prometheus can't scrape it | 2 min |
| `BackendNotReady` | The `backend` Service has no ready pod. Readiness checks MongoDB and the session store, so this is also the production database alert, since production's MongoDB runs outside the cluster | 1 min |
| `MongoNotReady` | Staging's MongoDB has no available pod | 1 min |
| `PodCrashLooping` | A container in production or staging keeps crashing | 5 min |

The SLO alerts use the release gate's limits and need at least 100 requests in the 5 minute window, like the gate. `BackendAuthLatencyHigh` also needs 20 requests on the password routes, so one or two slow logins don't fire it. The limits are written into the rules, so a change in `slo-thresholds.conf` needs the same change there. `test-rules.sh` fails when they differ. In production they only look at the live slot: a candidate getting test traffic on the idle slot is the gate's job, so a rejected release doesn't fire them. Production alerts have `severity: critical`, staging ones `severity: warning`. `BackendTargetDown` and `PodCrashLooping` look at every pod, so a broken candidate left on the idle slot fires them too.

With few real users, production may not reach 100 core requests in 5 minutes for long stretches, and then the SLO alerts stay silent. `BackendNotReady`, `BackendTargetDown` and `PodCrashLooping` don't depend on traffic, so they still cover it.

The chart's own alerts, such as `KubePodCrashLooping` and `TargetDown`, stay on. They cover the whole cluster and wait longer.

### Silence alerts

A silence stops notifications for matching alerts until it ends. The alerts still show as firing. For example, before a chaos test in staging:

    kubectl exec -n monitoring alertmanager-monitoring-kube-prometheus-alertmanager-0 -c alertmanager -- amtool silence add namespace=staging --duration=2h --author=<your-name> --comment="chaos test" --alertmanager.url=http://localhost:9093

It prints the silence's ID. To end it early:

    kubectl exec -n monitoring alertmanager-monitoring-kube-prometheus-alertmanager-0 -c alertmanager -- amtool silence expire <id> --alertmanager.url=http://localhost:9093

In the Alertmanager UI it's New Silence with the matcher `namespace="staging"`.

### Test the rules

    monitoring/test-rules.sh

Needs Docker. It checks every file in `rules/` with promtool and runs the unit tests in `tests/`, which feed made-up metrics through the rules and check which alerts fire and when. CI runs it on pull requests that change `monitoring/`.

## Uninstall

    kubectl delete -f monitoring/podmonitors/
    kubectl delete -f monitoring/rules/
    kubectl delete configmap -n monitoring -l app.kubernetes.io/part-of=howl2go-monitoring
    helm uninstall monitoring -n monitoring

`traefik-metrics.yaml` stays in place, since removing it would restart Traefik for no benefit. This also leaves the Prometheus volume, the `grafana-admin` Secret and the chart's CRDs in place, so a later install keeps the old data and password. To delete the stored metrics and the password as well:

    kubectl delete pvc -n monitoring -l app.kubernetes.io/name=prometheus
    kubectl delete secret grafana-admin -n monitoring

The **HOWL2GO staging backend recovery** dashboard shows Service traffic recovery
after replacement readiness, readiness duration, completeness and drops, with the
recorded deletion time as an annotation. Service success does not identify which
replica handled a request.

## Manual capacity and endurance results

The **HOWL2GO staging capacity and endurance** dashboard shows the soak result,
request count, dropped iterations and restoration at the top. The bar chart
compares achieved throughput across replica counts at each offered rate. The
donut chart counts passing and failing replica cases. The tables show detailed
throughput, latency and verdicts by replica count and offered rate,
and separate the spike, post-spike control and soak. Dropped iterations and HTTP
failures are reported separately. Missing measurements display a dash.

Download the sanitized `measurements.zip` from the experiment VM before it
expires and retain a copy independently of Actions artifacts. An operator can
preview the allowlisted gauges with:

    python3 scripts/performance/publish_capacity.py measurements.zip --execution 12345-1

Use the Actions run ID and attempt for the execution ID. After reviewing the
preview, run that command with `--publish` from a trusted monitoring host with
k6 and kubectl configured for the intended cluster. The publisher uses the
existing internal Prometheus receiver, with no direct connection from the
experiment runner to the shared cluster. Install the dashboard through the
existing monitoring installer in an agreed window.

In Grafana, select the execution and a time range covering the import time.
These gauges summarize completed stages. Use the original archive for detailed
resource evidence and the service overview for live cluster telemetry. Metrics
expire with Prometheus retention, so keep the archive for longer term evidence.
