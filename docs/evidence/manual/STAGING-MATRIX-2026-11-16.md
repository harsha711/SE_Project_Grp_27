# Historical staging resilience matrix: 2026-11-16

All eight scenarios were measured on the dedicated VCL experiment VM with
application snapshot `a48dd13`. The separate three-repeat baseline recorded
9,007 requests with zero failures, drops or restarts. This record keeps the
original outcomes; later fixes and measurements have separate dates/sources.

| Scenario | Original verdict | Recovery from fault attempt | Finding |
| --- | --- | ---: | --- |
| Backend pod | Passed | 7.233 s | One replacement, healthy recovery window. |
| Frontend pod | Passed | 9.470 s | Direct-Service recovery; no browser/ingress guarantee. |
| Process repeat | Passed | 9.607 s | A fully timed repeat passed; the first aborted attempt remains retained. |
| CPU | Passed | 21.439 s | Recorded client and resource windows passed the declared checks. |
| Memory | Target missed; recovered | 7.900 s | OOMKilled container restarted once, violating the zero-restart hypothesis; 1/702 fault requests failed. |
| Network latency | Passed | 21.222 s | Bounded perturbation and independent restoration verified. |
| MongoDB pause | Target missed; recovered | 46.951 s | 309/975 requests failed and 126 iterations dropped; readiness withdrew endpoints while liveness stayed 200. |
| Provider unavailable | Target missed; recovered | 16.608 s | Route returned `200 -> 500 -> 200`; retryable-503 expectation failed. |

The first process attempt exceeded its unchanged ten-failure budget with twelve
connection failures and aborted. Its incomplete fault timing/post window remains
in the excluded diagnostics. The later prospective repeat does not relabel it.
The provider application bug was subsequently corrected and measured as
`200 -> 503 -> 200` in [the later gate-runner record](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/197).
Memory and Mongo outcomes remain explicit misses, not successful availability
claims. Matched-route server SLOs can pass while client availability fails;
connection failures, pre-route errors and dropped work stay in client evidence.

Final audit found backend 2/2, frontend 2/2, MongoDB 1/1, live/ready HTTP 200,
original configuration restored, no provider fixtures or owned load processes,
and no production app pods. The final independent five-minute healthy control
had 3,003 requests and zero failures/drops; it is not a replacement baseline.
The separate frontend/backend smoke passed all thirteen thresholds.

Download [the compact raw record](evidence/staging-matrix-2026-11-16.zip), SHA-256
`7c0a45eb3c937e153e90abfda6b0ac79ceaabf84a88275bcd0c3f2b340498757` (`275026` bytes). `COMPACT-MANIFEST.json` records every
included file's size and hash and the hash of the original private archive.
Raw JSON report/traffic bytes are unchanged. The original private-archive README
is retained under an explicit historical name; the new compact README describes
only the files actually included here. Large source tarballs, local logs
and the original full-archive manifest are omitted and listed explicitly.
The source manifests remain included; this is a compact evidence export, not
an executable source distribution. The earlier private archive was credential
scanned; this export also rejects credential-bearing field names.

These observations are scoped to the recorded dedicated deployment, resources,
dataset and co-located generator. They do not certify production, multi-node
resilience, real external-provider availability, frontend ingress or alert delivery.
