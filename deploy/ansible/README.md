# VCL staging with Ansible

This playbook installs a single-node K3s cluster on a blank Ubuntu 24.04 amd64 VM, builds the two application images there, imports them into K3s and runs `deploy/staging/deploy.sh`. It uses K3s's Traefik ingress and local-path storage. The CI runner stays on its dedicated VM.

This depends on the staging files in PR #42. Merge that PR into `dev` and update this branch before provisioning. The playbook checks for the committed staging script before installing anything.

## Prerequisites

- On the controller: Git, Python 3 and `ansible-core` 2.17 or newer. No Ansible collections are needed.
- On VCL: a fresh Ubuntu 24.04 amd64 reservation with Python 3, SSH access and sudo. Allow at least 2 CPUs, 4 GB RAM and 20 GB free disk; more memory helps the frontend image build.
- The controller must reach SSH on the VM, using the campus network or VPN when needed. The VM needs outbound access to Ubuntu packages, GitHub, Docker Hub and npm. Allow inbound port 80 from the machine viewing staging. The Kubernetes API and admin kubeconfig do not need to be exposed.
- Commit the source you want to deploy. `git archive HEAD` transfers only committed application, CSV and staging files, so the VM needs no GitHub credentials. Uncommitted edits and local `.env` files are not transferred.

The role pins K3s to `v1.37.2+k3s1`. The release's installer verifies the downloaded binary against the release checksums. A different existing K3s version is rejected instead of upgraded. See [K3s configuration](https://docs.k3s.io/installation/configuration).

VCL's native nftables rules cannot be parsed by the iptables backend used by K3s. The role selects host legacy iptables, as described in [K3s known issues](https://docs.k3s.io/known-issues), and preserves the existing VCL nftables rules. It adds three native rules: API/kubelet access on ports 6443/10250 from `cni0` pods in `10.42.0.0/16`, and forwarding to/from that pod bridge. A startup service restores these scoped rules after reboot. It does not open external ports. Review and authorize these persistent firewall changes before running the playbook.

## Provision a new reservation

Run these commands from the repository root. Replace the host and username each time the reservation changes; neither belongs in a committed inventory.

```bash
export VCL_HOST='<vm-ip-or-ssh-alias>'
export VCL_USER='<ssh-user>'
ssh-copy-id "$VCL_USER@$VCL_HOST"
```

Verify the VM's SSH fingerprint when first connecting. `ssh-copy-id` asks for the login password once per new VM. Ansible's `-K` asks for the sudo password once per run; omit it if sudo is passwordless. Do not put passwords in inventory or command arguments.

For a non-default key, pass `-i /path/to/key.pub` to `ssh-copy-id`, `-i /path/to/key` to SSH and `--private-key /path/to/key` to Ansible.

For natural-language search, optionally read a Groq key into the controller's environment before the first deploy:

```bash
read -rsp 'Staging Groq key: ' GROQ_API_KEY; echo
export GROQ_API_KEY
```

The deploy task hides its environment and output from Ansible logs. The existing deploy script creates the staging Secret only once. Repeated runs preserve the JWT/session secrets, Groq key, MongoDB volume and seed Job. Changing the environment later does not rotate an existing Secret.

Provision and record the elapsed time and task recap:

```bash
set -o pipefail
/usr/bin/time -p ansible-playbook -i "$VCL_HOST," -u "$VCL_USER" -K \
  deploy/ansible/site.yml 2>&1 | tee /tmp/howl2go-provision-first.log
```

The trailing comma makes the host an inline Ansible inventory. The playbook accepts exactly one host. It waits for node readiness, staging rollouts and the seed Job, checks the frontend and backend readiness through ingress, and verifies that MongoDB contains menu items. A failed check stops the run.

Open `http://<vm-ip>/` with the host header `staging.howl2go.test`, or add `<vm-ip> staging.howl2go.test` to the controller's hosts file:

```bash
curl --fail -H 'Host: staging.howl2go.test' "http://$VCL_HOST/"
curl --fail -H 'Host: staging.howl2go.test' \
  "http://$VCL_HOST/api/proxy?path=/api/health/ready"
```

Use the actual IP in these curl commands if the SSH alias only resolves through SSH configuration.

If the VM's external port 80 is restricted, leave it restricted and use an SSH tunnel:

```bash
ssh -N -L 8080:127.0.0.1:80 "$VCL_USER@$VCL_HOST"
```

Then use `http://localhost:8080` with the `staging.howl2go.test` host header.

## Repeat and record idempotency

Run the same command with the same commit and VM, saving the output to `/tmp/howl2go-provision-second.log`. Compare the recap and record the two `real` times. The second run should report `changed=0` and `failed=0`; do not call it idempotent until the actual VM output confirms this. Temporary controller archive creation/removal and read-only checks do not count as target changes.

Images are rebuilt when the deployed commit changes. After import, the application pods restart so the existing `:dev` tags take effect. The successful revision is written to `/opt/howl2go/deployed-revision` only after the application checks pass. After manually resetting Docker or K3s's image store, remove that marker before rerunning. Check mode is unsupported because it cannot validate a cluster that has not been provisioned.

The kubeconfig remains root-readable on the VM. To inspect a failure:

```bash
ssh -t "$VCL_USER@$VCL_HOST" 'sudo k3s kubectl get pods,jobs -n staging'
ssh -t "$VCL_USER@$VCL_HOST" 'sudo k3s kubectl get events -n staging --sort-by=.lastTimestamp'
ssh -t "$VCL_USER@$VCL_HOST" 'sudo journalctl -u k3s --no-pager -n 100'
```

The staging deploy task uses `no_log` to protect the optional key. Inspect pod logs and events on the VM if that task fails. Failed deployments retain their source directory and cluster state for diagnosis. The controller archive is removed after success or failure.

## Validation

```bash
ANSIBLE_LOCAL_TEMP=/tmp/howl2go-ansible-local \
  ansible-playbook -i localhost, deploy/ansible/site.yml --syntax-check
bash -n deploy/ansible/files/images.sh
bash -n deploy/ansible/roles/k3s/files/firewall.sh
python3 -m unittest discover -s deploy/ansible/tests -v
```

The local tests cover image build/export/import failures, repeat runs, missing source and scoped firewall transactions without using Docker or changing a cluster. These checks do not prove VCL provisioning works. Record the VM image, CPU/RAM/disk, Git commit, K3s version, both play recaps, timing and HTTP results when testing on VCL.

### VCL results, 2026-11-10

The VM used Ubuntu 24.04.5, kernel `6.8.0-149-generic`, 4 CPUs, about 8 GB RAM and 78 GB available disk. The controller used Ansible 2.17.14; the VM used Docker 29.1.3 and K3s `v1.37.2+k3s1`.

The initial install crash-looped with `cmp sreg undef`. Preferring bundled tools reproduced the failure; host legacy iptables stopped the crashes. System pods then failed to reach the API through the VCL firewall. After explicit approval, the scoped pod rules restored DNS and storage. The failed Traefik installer pod was recreated after its CRD jobs completed. These repairs are included in the role's tool selection, firewall setup and prerequisite checks; the installer pod retry was a one-time recovery action.

| Run | Elapsed | Recap | Interpretation |
| --- | --- | --- | --- |
| Original attempt | 632.49 s | `ok=19 changed=6 failed=1` | Failed deployment with diagnostics/repair; not a provisioning success |
| Recovery run | 261.73 s | `ok=32 changed=4 failed=0` | Repaired VM, with existing image build cache |
| Committed fixes, image-update path | 81.18 s | `ok=37 changed=5 failed=0` | New source revision on the repaired VM; reused build cache |
| Same revision, repeated | 54.35 s | `ok=34 changed=0 failed=0` | Idempotency confirmed on this VM |

The final two runs used the same isolated validation commit, `9f69ce14ffc535e49b47a3d0a3b8b406d1dff1d5`, combining Ansible implementation `4f90912` with PR #42's staging dependency. Neither PR was merged into `dev` to perform this test. Both runs passed frontend ingress (HTTP 200), backend readiness (`status=ready`) and menu checks (1,146 records). Both backend and both frontend pods were ready, MongoDB's PVC was bound and the seed Job completed. The Secret, PVC and seed Job retained their UIDs and resource versions across the repeated run; no secret contents were read for this comparison. K3s had no further restarts after the legacy-backend fix, and the firewall startup service was enabled.

Raw local logs are `/tmp/howl2go-vcl-first.log`, `/tmp/howl2go-vcl-corrected.log`, `/tmp/howl2go-vcl-final-first.log` and `/tmp/howl2go-vcl-final-second.log`. These are temporary files, not committed artifacts. A successful clean-VM run of the corrected role, reboot behavior and Groq-backed search remain unverified; no Groq key was supplied. The successful times above must not be reported as provisioning times from a blank VM.

The MongoDB volume survives pod replacement within the reservation, but expires with the VM. Production deployment, runner registration, monitoring installation and the separate recovery/readiness-failure demonstration are outside this playbook.
