# Dedicated staging capacity and scaling study

This operator-run study requires the baseline runner (#152), the dedicated
experiment deployment (#190), and the manual safety helpers shipped with this
study. Both prerequisites are merged. Merge acceptance still requires a live run of
the current controller covering healthy and failing cases and interrupted restoration. It cannot run on ordinary shared staging or production.

It does not require the superseded controller/exporter/additional-runner stack
(#195/#197/#201/#204/#205). Keep `manual_cluster.py` and `dataset-receipt.mjs` with
the reviewed root-owned study installation. It is separate from release gates.

The protocol is recorded before measurement: compare one and two backend replicas
at 10, 20, 40, 80 and 160 offered requests/second. Each step has a 30-second warmup,
180 measured seconds and cooldown, with the existing 80/10/10 traffic mix and fixed
per-pod resources/dataset. Stop each series at its first unhealthy step.

The exploratory capacity screen requires client p95 ≤500 ms, failure ratio ≤1%,
zero drops/restarts, achieved throughput ≥95% offered and complete resource evidence.
Every fixed step must also pass the existing healthy-baseline assessment, including
zero request failures and per-operation offered-traffic consistency. The 1% error
and 95% throughput limits are additional outer guards, not permission to accept a
failed baseline. The reported bounds therefore use that stricter zero-error health
definition. This does not replace or relax the existing server-side SLO policy. Report a measured
sustainable lower bound and first failing offered rate; never claim an exact maximum
when the finite sweep only established a bound. A short study does not certify long
soak behavior or production capacity, especially with a co-located generator/monitoring.

A separate owned CPU HPA uses min 1/max 2 replicas and 60% requested CPU, with a
30-second scale-down stabilization window for this experiment only. It records
replica and CPU/memory timelines during five minutes of load and three idle minutes.
Static-baseline comparability can fail while replicas intentionally change; preserve
that raw result, use the separate HPA timeline, and never relabel it a qualified baseline.
Missing metrics or absent scaling transitions remain explicit, not zero-delay success.

From a reviewed root-owned manual-study installation, with a root-private
JSON environment containing the validated dedicated URLs, dataset, candidate/reference
pins and cluster UID:

```bash
python3 scripts/performance/capacity.py \
  --config /private/path/to/capacity-environment.json \
  --output /private/path/to/fresh-capacity-results \
  --execute-staging
```

Do not put credentials in command arguments. The config follows the gate's validated
staging environment; its PATH/tools and source installation must be operator-owned.
Only the platform operator runs this CLI; the unprivileged CI account has no general
sudo and cannot use its launcher to select this command.

Input validation and live cluster/dataset checks precede changes. A shared gate lease
prevents overlapping studies; backend UID/template/owner checks and resource-version
preconditions protect every scale mutation. An existing backend HPA is refused.
The study removes only its UID-bound owned HPA, restores two backend replicas and
rechecks the dedicated dataset/cluster receipt. Cancellation and launch failure run
cleanup; foreign replacements are preserved and cleanup is reported incomplete.
SIGKILL or VM loss still requires an operator to check the ownership annotation,
owned HPA and replicas before starting another run.

If the API is unavailable during restoration, cleanup remains unverified: replicas
can stay at the last requested value and an owned HPA can remain. Stop other
experiments and restore API access first. Verify the context, cluster UID,
Deployment UID and `howl2go.dev/capacity-owner` against this study's records;
never clean up a replacement or another operator's objects. Inspect before acting:

```bash
kubectl --context "$CONTEXT" -n staging get deployment/backend hpa -o yaml
```

If the study's HPA remains, verify its recorded UID and owner, then delete only
that UID (substitute its verified name and UID):

```bash
printf '{"preconditions":{"uid":"%s"}}' "$VERIFIED_HPA_UID" | kubectl --context "$CONTEXT" delete --raw "/apis/autoscaling/v2/namespaces/staging/horizontalpodautoscalers/$VERIFIED_HPA_NAME" -f -
```

After the HPA is gone, reread the Deployment and restore its two replicas with
preconditions on the verified current count and resource version:

```bash
kubectl --context "$CONTEXT" -n staging scale deployment/backend --replicas=2 --current-replicas="$VERIFIED_CURRENT_REPLICAS" --resource-version="$VERIFIED_RESOURCE_VERSION"
kubectl --context "$CONTEXT" -n staging rollout status deployment/backend --timeout=180s
```

Recheck dataset/cluster ownership and both ready backends before clearing only
this study's owner annotation or starting another run. Manual restoration does
not retroactively turn the failed run's cleanup receipt into a pass.

`study.json` retains protocol, per-step report hashes, CPU/memory/restart summaries,
capacity bounds, HPA observations and cleanup outcome. Exact per-step raw reports are
under `cases/vcl/`. Keep failed steps; never count missing evidence as healthy. No
measured capacity value is claimed until the complete study and cleanup are recorded.

```bash
python3 -m unittest discover -s scripts/performance/tests -p test_capacity.py -v
```

Repeated SIGINT/SIGTERM are ignored once restoration begins; original handlers
are restored afterwards. Historical manual evidence is retained under
`docs/evidence/manual/` with its unchanged checksums, separate from gate acceptance.

[Current controller acceptance](../../docs/evidence/capacity/2026-11-22-capacity.md)
records fresh reference runs, one/two-replica capacity bounds, separate HPA
observations, generator failure and repeated interruption during restoration,
with an independent final readiness/monitoring check and a checksummed archive.

The original CLI still defaults to one/two replicas. Explicit
`--replicas 1,2,3` enables the bounded three-replica comparison; rerun every
replica count in the same cohort. The [manual endurance study](ENDURANCE.md)
combines this comparison with separate HPA, spike, recovery control and a full
two-hour soak, retaining node/generator resource evidence.
