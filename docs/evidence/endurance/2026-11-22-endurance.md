# Dedicated capacity, spike and endurance acceptance

Application/image source: `69af81ea1acad9967c8e0c24a2367ab2ebc94102`. Trusted controller:
`b3bbf84e77f816b5df06424a7f4a72b5f6b7f503`. Workload SHA-256: `6dde13bcba4b9469145bb4215d4e0101495830e0e7445831ac0e9ea254d900b2`.
The fresh reference and every measured case have this same workload digest,
application, dataset and fixed per-pod resources. The reference controller commit
was `cd30e8c26ad750359673543e2e54f252633753b9`; controller-only lifecycle fixes changed no
benchmark files. All measured benchmark snapshots were clean.
This is a single dedicated VCL cohort, separate from earlier historical results.

Three qualified five-minute reference repeats completed 9,006
requests. The one/two/three replica series each stopped at its first unhealthy step.
The archive retains unchanged raw k6 measurement summaries and identity-redacted
report wrappers, original report hashes, images/resource snapshots and CPU/memory
series. Missing samples are not counted as passing evidence.

| Replicas | Offered RPS | Delivered RPS | p95 ms | Failures | Drops | Capacity healthy |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 10 | 9.998 | 337.571 | 0 | 0 | True |
| 1 | 20 | 19.974 | 338.619 | 0 | 0 | True |
| 1 | 40 | 39.946 | 360.584 | 0 | 0 | True |
| 1 | 80 | 47.652 | 2252.595 | 0 | 5779 | False |
| 2 | 10 | 9.998 | 339.067 | 0 | 0 | True |
| 2 | 20 | 19.975 | 335.628 | 0 | 0 | True |
| 2 | 40 | 39.941 | 342.266 | 0 | 0 | True |
| 2 | 80 | 47.174 | 2559.295 | 1 | 5811 | False |
| 3 | 10 | 9.987 | 331.748 | 0 | 0 | True |
| 3 | 20 | 20.003 | 334.653 | 0 | 0 | True |
| 3 | 40 | 39.939 | 344.456 | 0 | 0 | True |
| 3 | 80 | 53.056 | 2473.045 | 3 | 4804 | False |

Measured healthy lower bounds: 1 replica(s): 40 RPS, 2 replica(s): 40 RPS, 3 replica(s): 40 RPS.
First unsuccessful offered rates and their exact reasons remain in the records;
missing measurements do not establish saturation. No exact maximum is claimed.

The separate min1/max2 HPA reached two ready replicas at
36.04 seconds and one at 393.828
seconds, both from HPA creation. CPU/memory evidence complete:
True. After restoring two replicas, the controller waited
90 seconds for fresh-pod rate telemetry before starting the spike.

The existing 10-to-100-RPS spike assessment was **False**.
Its failed requests/drops remain findings, not a reason to weaken thresholds.
The subsequent five-minute control at 20 RPS was healthy:
**True**.

The full soak scheduled **7200 seconds** and observed
**7200.318 seconds**, at 20 offered RPS:
144,002 measured requests, 0 failures and
0 dropped iterations. The overall p95 (333 ms) is driven by login (p50
333 ms); cart p95 was 27 ms and profile p95 was 22 ms. Healthy assessment:
**True**. A failed full-duration hypothesis remains failed;
completion is not permission to relabel it healthy.

## Resource observations

The JSON summary joins node/generator/DB/throttling samples to each actual measured
window. These are sampled means, not inferred limits or a substitute for the raw
series. k6 executable CPU/RSS, node busy/steal/I/O-wait and available memory,
backend throttling, MongoDB and per-pod resource records are retained.

| Replicas | Offered RPS | Node busy cores | k6 cores | MongoDB cores | Backend throttled seconds/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 1.433 | 0.020 | 0.014 | unavailable |
| 1 | 20 | 1.940 | 0.029 | 0.021 | unavailable |
| 1 | 40 | 2.703 | 0.041 | 0.032 | unavailable |
| 1 | 80 | 3.823 | 0.048 | 0.036 | unavailable |
| 2 | 10 | 1.432 | 0.019 | 0.016 | unavailable |
| 2 | 20 | 1.901 | 0.029 | 0.022 | unavailable |
| 2 | 40 | 2.731 | 0.043 | 0.035 | unavailable |
| 2 | 80 | 3.790 | 0.047 | 0.039 | unavailable |
| 3 | 10 | 1.345 | 0.018 | 0.013 | unavailable |
| 3 | 20 | 1.894 | 0.028 | 0.022 | unavailable |
| 3 | 40 | 2.843 | 0.043 | 0.032 | unavailable |
| 3 | 80 | 3.925 | 0.052 | 0.039 | unavailable |

The host has four vCPUs. At 80 offered RPS, sampled node busy CPU averaged
3.790–3.925 cores; backend pod CPU means summed to about 2.52–2.67 cores.
The generator averaged only 0.047–0.052 cores and MongoDB 0.036–0.039 cores.
The observed constraint is shared-node CPU contention dominated by application
work, together with the fixed 20-VU-per-operation budget (60 total), which drops
iterations as response times increase. These observations do not show a MongoDB
or generator CPU bottleneck. They do not isolate application code from other
host CPU consumers; no exact maximum or universal root cause is claimed.

Backend/frontend pods request 100m CPU and 128Mi memory with 256Mi memory limits;
MongoDB requests 100m/256Mi with a 512Mi memory limit. None has a CPU limit.
The CFS throttling metric was unavailable throughout; it is not reported as zero
and cannot establish the absence or presence of throttling. Resource settings were
read independently again after cleanup and are retained in the JSON receipt.
Recommend two backend replicas for redundancy, the measured conservative 20-RPS
operating point, and a separate generator/more host CPU before claiming benefit
from additional replicas or higher throughput.

The selected operating point is conservative for this
hardware and dataset, not production capacity. The exploratory client criterion
does not certify the server-side release SLOs or long-term absence of memory leaks.

## Failure, cancellation and restoration

An unqualified reference was refused before output or deployment mutation.
A separate native cancellation after reaching one ready backend retained the
interrupted/nonzero result, ignored repeated signals during cleanup and restored
two replicas. Linux contracts also verify forwarding cancellation through the
fixed launcher before export. The installed fixed launcher also rejected an
unexpected argument with exit 2 before creating any job. A short soak is rejected
in isolated contracts.

Independent final verification confirmed backend readiness and frontend HTTP 200,
two ready replicas per app, unchanged isolated dataset/images, no owned load
processes, HPA or capacity annotation, and **17/17
active Prometheus targets up**. No production application was deployed; MongoDB
outage testing was not performed. All traffic targeted the isolated staging DB.

[Measurement archive](2026-11-22-endurance.zip), [negative acceptance](2026-11-22-endurance-negative.zip),
and [compact summary/independent receipt](2026-11-22-endurance.json).
Measurement archive SHA-256: `7c364c8feb02be978fe1116e9d852e1240f57bb4822c64b35996e1d25c63ec9c`.

The manual workflow and fixed launcher are separate from release gates. Native
execution does not claim an actual GitHub Actions dispatch, runner registration,
protected environment activation or production rollout. Those owner integration
steps remain explicit prerequisites.
