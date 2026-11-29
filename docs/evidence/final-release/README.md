# Final release evidence: rebuilt cluster and v0.6.1

On 2026-11-27 the platform was rebuilt on four new VCL machines (K3s server, agent, database host, and the deploy runner on the server). Three release evaluation runs were repeated on it, and then v0.6.1 was released through the workflows. Times are UTC unless a screenshot says otherwise.

## Provisioning

- `deploy/ansible/site.yml` from `main` at `be8eaff`: first run 15 min 19 s with 0 failed tasks. Repeat run 4 min 15 s, with one change on the server: the deploy runner directory's mode is reset after the runner archive is unpacked. The agent and database host reported no changes.
- A live production backend pod was deleted. Kubernetes replaced it and the new pod was ready in about 7 s, and 40 of 40 health checks during that time succeeded.

## Release evaluation runs on the rebuilt cluster

These ran `scripts/release/release.sh backend <image> <version> production` by hand on the server. That is the script `production.yml` runs for each component. The faults come from the backend's test-only fault injection, set on the candidate slot only. The result files are in [runs/](runs/), in the same format as the [Depth 2 evidence](../depth2/README.md).

| Run | Candidate | Result | Time | Users |
| --- | --- | --- | --- | --- |
| E1 | Healthy | Released: users moved from blue to green | 16:49:17 to 17:01:57 | 0 of 3,612 test requests failed |
| E3 | 500 ms extra latency | Rejected by the preview gate (core p95 0.975 s, limit 0.3 s) | 17:07:19 to 17:13:52 | Stayed on green |
| E5 | 5% errors starting 470 s after start | Passed the preview gate and was switched in. The live check failed (6 of 594 requests, 1.01%) and `rollback.sh` moved users back | 17:14:11 to 17:22:42 | On the faulty version for 118 s (17:20:38 to 17:22:36) |

After each run the release-test cleanup Job completed and removed the carts and sessions the test traffic created.

![Grafana blue/green dashboard during E5 (times in EST): users move to the faulty blue slot at 12:20:38 and back to green two minutes later. The 5-minute error rate shown here peaks near 0.15%. The live check failed on the test traffic's own failures, 1.01% of its requests.](grafana-E5-rollback.png)

## v0.6.1 through the workflows

- Pushing `release/v0.6.1` started [staging run 46041848392](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46041848392). It passed in 17 minutes: smoke check, SLO check under load and pod recovery (ready in about 9 s, traffic back in about 11 s, no dropped requests).
- [PR #283](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/283) was approved and merged into `main` at 18:24:04. The push started [production run 46049185241](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46049185241) at 18:24:06.
- The run found that both components had changed. The backend was switched from green to blue at 18:31:11, and the frontend from blue to green at 18:43:47, each after passing its preview gate and then its live check. 0 of 6,983 test requests failed.
- The release was published as [v0.6.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/releases/tag/v0.6.1) at 18:50:06. Nobody approved or ran anything between the merge and the publish. The whole run took 26 min 3 s.
- The previous versions kept running in the idle slots for rollback.

![Grafana blue/green dashboard during the v0.6.1 release (times in EST).](grafana-v061-production-release.png)

Not covered: the release job's "save results" step failed on the Actions storage quota, so the run has no results artifact. That step does not block a release.
