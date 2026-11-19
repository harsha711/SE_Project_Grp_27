# Monitoring

## Staging release-check results

The internal Prometheus remote-write receiver accepts the existing k6 tool's
low-volume release metrics. It adds no ingress or external Service. After the
monitoring owner reviews and deploys `helm/values.yaml`, `install.sh` also installs
`dashboards/staging-release-checks.json` through the existing dashboard sidecar.

After the staging SLI integration, the release job sets
`RELEASE_CHECK_METRICS=true` to stream workload metrics.
The separate `scripts/release/publish_check.py` step publishes only allowlisted
gauges from that exact run's report, using k6's built-in remote-write output,
then queries Prometheus to verify every gauge was ingested. Labels are fixed
`namespace=staging`, check name, release branch, candidate version and run/attempt.
No URLs, bodies, credentials, user IDs or account emails become labels. Standard
request tags exclude the URL and connection IP. Retention remains seven days.

The receiver is unauthenticated and accepts arbitrary metric names from any
reachable pod. A pod can forge both `k6_*` dashboard results and backend
`http_server_request_duration_seconds_*` series that feed production SLO rules.
Internal ClusterIP access and the absence of an external route limit exposure,
but there is no NetworkPolicy or write authentication protecting it from pods.
This relies on trusted workloads/operators in the class cluster and requires
explicit monitoring-owner acceptance before enabling it on the release cluster;
that acceptance is still pending. Untrusted workloads require an isolated or
authenticated receiving path.

Enabling the receiver restarts Prometheus once. Prefer the Ansible monitoring
role, which holds the production lock. Apply a manual install only between
releases with no active gate; a restart can leave gaps that make a gate fail.

The dashboard distinguishes failed verdicts (`0`), passes (`1`), incomplete
evidence (`release_check_complete=0`) and absent results (No result). It does not
zero-fill missing data or average p95 values across releases. Finished runs'
series naturally stop after Prometheus's lookback; select their time range to
inspect their history. Recovery and fault markers remain empty unless a check
actually supplies them. The release workflow currently produces neither
`fault_at` nor `recovery_seconds` and injects no faults. These are placeholders
for a recovery producer; the recorded annotation came from the separate manual
validation controller, not the release workflow.

Publication failure emits a workflow warning and a retained unsuccessful
`publication.json` receipt. It never rewrites the gate report or makes a failed
gate succeed. A failed preflight with no report can publish an explicit incomplete
result; a missing report from a supposedly successful gate is refused.

This integration expects the staging SLI step (`id: staging_sli`) to be present.
The publication step follows that producer and uses the
existing `deploy` runner and requires no second runner, SSH controller, Pushgateway
or additional application dependency. Validate deployed receiver ingestion and
Grafana installation separately from the fixture tests.

[Measured ingestion and dashboard acceptance](../docs/evidence/staging-checks/2026-11-19-metrics.json)
retains successful publication/readback for healthy, degraded and restored
staging runs. Queries through Grafana's actual Prometheus data source returned
the three verdicts (1, 0, 1), all three workload operations, p95 series and the
real injection-time annotation. No recovery time was invented for the SLI check.
The dashboard model and data-source queries were checked; browser rendering was
not checked. These are manual test-VM results. A release-branch Actions execution
still requires the merged workflow and owner activation of the deploy runner;
the monitoring owner must deploy the receiving change on the release cluster.

Prometheus, Grafana and Alertmanager, installed from the kube-prometheus-stack Helm chart.

- Prometheus collects and stores metrics. It keeps 7 days of data, up to 4 GB, on a 5 GB volume.
- Grafana shows the metrics as dashboards.
- Alertmanager receives alerts from Prometheus and routes them.

The settings are in `helm/values.yaml`. The chart version is pinned in `install.sh`.

## Install or upgrade

Needs `kubectl` and `helm`, with `kubectl` pointing at the cluster.

    monitoring/install.sh

The same command does both, so it's safe to re-run. Helm's revision number goes up on every run, even when nothing changed.

The Grafana admin password is stored in the `grafana-admin` Secret, never in the repo. To use the same password on every cluster, set `GRAFANA_ADMIN_PASSWORD` when running the script:

    GRAFANA_ADMIN_PASSWORD="$(cat /path/outside/the/repo)" monitoring/install.sh

Any password of 12 or more letters and digits works, for example one from a password manager or `openssl rand -hex 16`. Other characters are refused, because Grafana reads `${...}` in a password as a variable. Keep it outside the repo, in a password manager or in a file only you can read (`chmod 600`), and pass it in the environment as above, never as an argument to another command. Automation with no password to pass should leave the variable unset: an empty value is refused. `monitoring/tests/install.test.sh` tests this against a fake `kubectl` and `helm`, so it needs no cluster.

If the Secret holds a different password, the script updates it and restarts Grafana, so the new password works straight away. Grafana keeps no data of its own (dashboards come from this folder), so the restart loses nothing. If a run stops right after printing `updated grafana-admin secret`, restart Grafana by hand with `kubectl rollout restart deployment/monitoring-grafana -n monitoring`, since the next run sees the same password and skips the restart. Without the variable, a random password is generated on the first run, and re-running keeps whatever password the Secret has.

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
