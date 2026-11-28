# VCL staging with Ansible

This playbook installs K3s on one or more blank Ubuntu 24.04 amd64 VMs, builds the two application images there, imports them into K3s and runs `deploy/staging/deploy.sh`. With a `db` host in the inventory it also sets up production against a MongoDB host outside the cluster. It uses K3s's Traefik ingress and local-path storage. The CI runner stays on its dedicated VM.

This uses the staging files merged in PR #42. The playbook checks for the committed staging script before installing anything.

## Prerequisites

- On the controller: Git, [uv](https://docs.astral.sh/uv/), and the pinned `ansible-core` 2.17.14 on Python 3.13. No Ansible collections are needed. Install it with:

  ```sh
  uv tool install --python 3.13 ansible-core --with-requirements deploy/ansible/requirements.txt
  ```
- On VCL: a fresh Ubuntu 24.04 amd64 reservation with Python 3, SSH access and sudo. Allow at least 2 CPUs, 4 GB RAM and 20 GB free disk; more memory helps the frontend image build.
- The controller must reach SSH on the VM, using the campus network or VPN when needed. The VM needs outbound access to Ubuntu packages, GitHub, Docker Hub and npm, and the server also to `get.helm.sh`, the prometheus-community chart repository and the container registries its images come from (`quay.io`, `registry.k8s.io`, `docker.io`). Allow inbound port 80 from the machine viewing staging. The Kubernetes API and admin kubeconfig do not need to be exposed.
- Commit the source you want to deploy. `git archive HEAD` transfers only committed application, CSV and staging files, so the VM needs no GitHub credentials. Uncommitted edits and local `.env` files are not transferred.

The role pins K3s to `v1.37.2+k3s1`. The release's installer verifies the downloaded binary against the release checksums. A different existing K3s version is rejected instead of upgraded. See [K3s configuration](https://docs.k3s.io/installation/configuration).

VCL's native nftables rules cannot be parsed by the iptables backend used by K3s. The role selects host legacy iptables, as described in [K3s known issues](https://docs.k3s.io/known-issues), and preserves the existing VCL nftables rules. It adds four native rules: API, kubelet and node-exporter access on ports 6443/10250/9100 from `cni0` pods in `10.42.0.0/16`, forwarding to/from that pod bridge, and ports 6443/tcp, 10250/tcp, 9100/tcp and 8472/udp (flannel VXLAN) from the cluster nodes' private IPs. Prometheus scrapes node-exporter on each node's private address: from a pod on the same node the request comes from `cni0`, and from another node it arrives from that node's address, so 9100 is in both rules. The node list is stored in `/etc/howl2go/k3s-peers` and in the rule's comment. A startup service restores these scoped rules after reboot.

The cluster nodes and the `db` host share one script, `files/firewall.sh`. Each rule is found by its comment and compared in full with the rule the run wants. If it differs, or if more than one rule carries the comment, every rule with that comment is replaced in one nftables transaction. A changed node list, a rule left by an earlier run and a rule edited by hand are all repaired by the next run. Rules with other comments are never touched.

The node list is every cluster node in the inventory, not only the hosts in the run. With `--limit`, the run reads the addresses of the nodes it leaves out, so their access stays in every rule; if one of them can't be reached, the run stops before changing anything. A `--limit` run that includes the `db` host has to include at least one cluster node; otherwise it stops before changing the `db` host. It does not open external ports. Review and authorize these persistent firewall changes before running the playbook.

## Provision a new reservation

Run these commands from the repository root. Replace the host and username each time the reservation changes; neither belongs in a committed inventory.

```bash
export VCL_HOST='<vm-ip-or-ssh-alias>'
export VCL_USER='<ssh-user>'
ssh-copy-id "$VCL_USER@$VCL_HOST"
```

Verify the VM's SSH fingerprint when first connecting. `ssh-copy-id` asks for the login password once per new VM. Ansible's `-K` asks for the sudo password once per run; omit it if sudo is passwordless. Do not put passwords in inventory or command arguments.

For a non-default key, pass `-i /path/to/key.pub` to `ssh-copy-id`, `-i /path/to/key` to SSH and `--private-key /path/to/key` to Ansible.

Give the playbook the Groq key and the Grafana admin password in an encrypted file (see [Secrets in Ansible Vault](#secrets-in-ansible-vault)) or, without one, in the environment as below.

For natural-language search, optionally read a Groq key into the controller's environment:

```bash
read -rsp 'Groq key: ' GROQ_API_KEY; echo
export GROQ_API_KEY
```

The deploy task hands the key to the deploy script on stdin, so it stays out of process arguments and `-vvv` output, and hides its output from Ansible logs. Every run compares the key with the one stored in staging and, with a `db` host, in production. A different key replaces only that value and restarts the backend pods that read it: the staging backend, and both production backend slots. The same key, or no key, changes nothing, so repeated runs preserve the JWT/session secrets, MongoDB volume and seed Job. On an experiment VM the key is stored only when the Secret is first created. The key must be a single line; the run stops before changing anything otherwise.

The Grafana admin password is required (see [Monitoring](#monitoring)). Use the team's shared one, so every reservation has the same login:

```bash
read -rsp 'Grafana admin password: ' GRAFANA_ADMIN_PASSWORD; echo
export GRAFANA_ADMIN_PASSWORD
```

Provision and record the elapsed time and task recap. With a vault file, add `--vault-password-file deploy/ansible/.vault-pass`:

```bash
set -o pipefail
/usr/bin/time -p ansible-playbook -i "$VCL_HOST," -u "$VCL_USER" -K \
  deploy/ansible/site.yml 2>&1 | tee /tmp/howl2go-provision-first.log
```

The trailing comma makes the host an inline Ansible inventory. With a single host, that host is the K3s server; for more nodes see below. It waits for node readiness, staging rollouts and the seed Job, checks the frontend through ingress and backend readiness from a frontend pod through `BACKEND_URL` (the backend Service), and verifies that MongoDB contains menu items. A failed check stops the run.

Open `http://<vm-ip>/` with the host header `staging.howl2go.test`, or add `<vm-ip> staging.howl2go.test` to the controller's hosts file:

```bash
curl --fail -H 'Host: staging.howl2go.test' "http://$VCL_HOST/"
ssh "$VCL_USER@$VCL_HOST" \
  "sudo k3s kubectl exec deployment/frontend -n staging -- node -e \"fetch(process.env.BACKEND_URL + '/api/health/ready').then(async r => { console.log(await r.text()); process.exit(r.status === 200 ? 0 : 1); })\""
```

Use the actual IP in these curl commands if the SSH alias only resolves through SSH configuration.

If the VM's external port 80 is restricted, leave it restricted and use an SSH tunnel:

```bash
ssh -N -L 8080:127.0.0.1:80 "$VCL_USER@$VCL_HOST"
```

Then use `http://localhost:8080` with the `staging.howl2go.test` host header.

## Secrets in Ansible Vault

The playbook reads three secrets from `deploy/ansible/vault.yml` when that file exists, encrypted with `ansible-vault`. `vault.example.yml` shows its contents:

| Variable | Environment variable | Required |
| --- | --- | --- |
| `vault_groq_api_key` | `GROQ_API_KEY` | No; without it search stays off on a new cluster |
| `vault_grafana_admin_password` | `GRAFANA_ADMIN_PASSWORD` | Yes, at least 12 letters and digits |
| `vault_github_admin_token` | `GITHUB_ADMIN_TOKEN` | No; without it the run registers no deploy runner (see Deploy runner) |

`group_vars/all.yml` is the only place that decides between them: an environment variable that is set and not empty wins over the vault, so unset a leftover one before relying on the vault. Without the file, only the environment counts. The run stops before changing any host when the file isn't encrypted or can't be decrypted, even if the environment has both values, and when the resulting Grafana password is missing or invalid. A `--limit` run that leaves the server out doesn't read the file. Syntax checks and the tests need no vault password.

Keep the vault password in your own password manager and in `deploy/ansible/.vault-pass`, next to the vault file, readable only by you. `.gitignore` ignores every `*vault-pass*` name, so git never offers it for a commit:

```bash
(umask 077; read -rsp 'Vault password: ' p; echo; printf '%s\n' "$p" > deploy/ansible/.vault-pass)
chmod 600 deploy/ansible/.vault-pass
```

Create the file. The editor opens an empty file; type the lines from `vault.example.yml` with the real values in quotes. Only the encrypted version is written to the repository folder:

```bash
ansible-vault create --vault-password-file deploy/ansible/.vault-pass deploy/ansible/vault.yml
head -n 1 deploy/ansible/vault.yml   # $ANSIBLE_VAULT;1.1;AES256
```

View or edit it with `ansible-vault view` or `ansible-vault edit` and the same option. Never run `ansible-vault decrypt` on it, which leaves the values in plain text. Set `ANSIBLE_VAULT_PASSWORD_FILE` instead of passing the option each time, if you prefer.

Whether the encrypted file is committed is the team's choice; the playbook reads it from the controller either way and never copies it to a host. If it isn't committed, keep it out of `git add` and copy it, with `.vault-pass`, into each checkout you provision from. If it is, anyone who can read the repository can try vault passwords offline for as long as the history exists, so use a long random one.

- **Rotate a value:** make the new Groq key or Grafana password, put it in with `ansible-vault edit`, run the playbook, check that search and the Grafana login work, then revoke the old one. Update the `GROQ_API_KEY` GitHub secret at the same time (`app/docs/CI.md`): the release workflow stores its own key in staging, so a stale one would put the old key back.
- **Change the vault password:** `ansible-vault rekey --vault-password-file deploy/ansible/.vault-pass --new-vault-password-file <new-file> deploy/ansible/vault.yml`, then replace the old password file. This protects only the new file: earlier committed versions still open with the old password.
- **Vault password leaked:** rekey, and rotate every value, since anyone with an earlier copy of the file can read them.
- **Vault password lost:** nothing in the file can be recovered. Delete it and create a new one with a new Groq key and Grafana password; the next run replaces the stored ones.
- **Key absent:** an empty or missing `vault_groq_api_key` keeps whatever key the cluster has. Removing a key from the vault doesn't remove it from the cluster; revoke it at Groq.

Tested on a fresh three-VM VCL reservation (2026-11-27), with neither secret in the environment: a wrong vault password stopped the run before any host changed; a run with the vault provisioned all three VMs (15 min), with the vault's Groq key in the staging and production Secrets and its Grafana password accepted at login; a rerun took 4 min and changed nothing from this playbook's secrets. Replacing the key in an existing Secret is covered only by the tests against a fake cluster.

## Provision several reservations

Reserve the VMs, connect to each once, and list them in an inventory. Copy the template and replace its placeholders with the reservations' IPs; git ignores `inventory.ini`, so the IPs stay out of commits:

```bash
cp deploy/ansible/inventory.example.ini deploy/ansible/inventory.ini
```

Then pass `-i deploy/ansible/inventory.ini` instead of the inline host. Leave the `db` group empty for a cluster without production (see below). Exactly one host goes in `server`; every other host joins it as an agent. Nodes talk over their private interface, `eth0` by default (set `k3s_node_iface` if it differs), because VCL's default route uses the public one. On a VM provisioned before nodes were pinned to that interface, the next run restarts K3s once and the node's IP changes to the private address.

If you replace an agent reservation, the old node stays in the cluster as NotReady. The playbook waits only for the nodes in the inventory, so the run still passes, but delete the old node with `sudo k3s kubectl delete node <old-node-name>` on the server so pods still bound to it are cleaned up instead of waiting out the eviction timeout.

Every node builds and imports the images itself, tagged only with the deployed commit, since there is no registry, so pods can run on any node. The deploy and checks run on the server. A failure on any node stops the run on all of them before the deployed revision is recorded.

## Production with a database host

Add a third reservation in a `db` group. It stays out of the cluster:

```ini
[server]
<server-vm-ip>

[agents]
<agent-vm-ip>

[db]
<db-vm-ip>
```

After the cluster play, two more plays run:

- **On the `db` host:** Docker runs `mongo:4.4.30`, pinned by digest in `group_vars/all.yml`, with authentication, listening only on the private IP and localhost. The root password is generated once into `/opt/howl2go-db/mongo.env` (root-only) and kept on later runs. Each run logs in with it before production is touched; if the file was lost or edited, the run stops there, because the data volume keeps the original password. The root password never leaves the `db` host and is used only by this role, so keep a copy of that file somewhere safe. The backend logs in as a second user, `howl2go_app`, whose password is generated once into `/opt/howl2go-db/app.env` and kept on later runs. That user can read and write the `howl2go` database and nothing else: it can't drop another database or create users. Each run sets its password and role again, so a change made by hand doesn't last. Any pod on a cluster node can reach port 27017, because a pod's traffic leaves with its node's address and the cluster has no NetworkPolicy; only the `production` namespace is expected to connect, and only it holds the password. One nftables rule, tagged `howl2go-mongo` with the node list, lets only the cluster nodes reach port 27017, and a startup service restores it after reboot. Only rules with that tag are replaced; an untagged rule for 27017 added by hand stays until you delete it. A nightly backup is scheduled; see below.
- **On the server:** the production lock that the release scripts also use (`scripts/release/README.md`) is taken at the start of the run, before any host changes, once production exists in a running cluster. The run holds it through the K3s, Traefik and `db` host changes and the production play, and releases it when the production play ends, or as soon as any play fails. While a release or another playbook run holds the lock, the run fails straight away and changes nothing on any host. On a cluster's first production deploy, or with K3s stopped, it is taken at the start of the production play instead. A run whose inventory has no `db` host still takes it when production exists, since it still changes K3s, Traefik and monitoring, and releases it at the end of the cluster play, since the production play doesn't run then (with an inline inventory it matches no host at all). A run started with `--limit` that leaves out the server takes no lock. Each run takes it under its own name, so this includes a second run of the same commit. A run that was killed keeps the lock until it expires; the error says how to release it sooner. Before anything changes, the run stops if an existing production slot runs a tag that moves between builds (`:dev`, `:latest` or no tag), naming them. Delete the idle ones and rerun to recreate them on this commit; for a live one, release a fixed tag to the idle slot and switch first. `backend-secrets` is created in `production` once, with the application user's database URI and generated JWT and session secrets, sent through stdin so no value appears in process arguments or logs. If the database host's address changes, or the Secret still holds the root login from an older run, only `MONGODB_URI` is updated. Each backend slot records the Secret version it was started with and restarts whenever the Secret has changed since: after this run's update, on the rerun after a run that updated it and then failed, or after a hand edit. The first run that records the version restarts both backend slots once. `scripts/release/setup-production.sh` creates any missing slots, Services and ingress, with new slots on this commit's image tag. Existing slots keep their image, so a restart re-runs the same code; production changes version only through a release. Their replicas, pull secret, tolerations and node spread are brought to the current manifests, so a production built by an older commit ends up with the same shape as a new one. The menu is seeded with the staging seed Job only while production has no menu items, running the live backend slot's image. The run then checks backend readiness through the live `backend` Service and the frontend through the catch-all ingress.

MongoDB uses host networking rather than a published port. Docker accepts a published port in its own forwarding rules before the INPUT chain is checked, so a port published that way is reachable from any VCL address even with a scoped INPUT rule. With host networking, the scoped rule and VCL's final reject are what decide.

Without a `db` group these plays do nothing. Images are built and imported on each node, not pulled from a registry, so a node that joins after production's first deploy doesn't have that commit's image and can't run its slots until they are released from a registry (#80). Because each slot's two replicas must run on different nodes, the replica placed on that node stays in `ImagePullBackOff`: a restart or rollout of the slot times out, and the release SLO gate fails on its missing-pod check. Until the first release from the registry, copy the image to the new node (`docker save` on an old node, `k3s ctr images import` on the new one), or provision every node before production's first deploy.

### Backups

Production's data has two nightly copies, each keeping the newest 7 dumps of the `howl2go` database:

- **On the `db` host,** at 03:00 UTC: the `howl2go-mongo-backup.timer` systemd timer runs `mongodump --archive --gzip` inside the MongoDB container and writes to `/var/backups/howl2go-mongo` (root-only). The first playbook run on a host takes one dump straight away, so a broken backup fails the run.
- **On the K3s server,** at 03:30 UTC: the `mongo-backup` CronJob in `production` reads the database through `MONGODB_URI` and writes to `/var/backups/howl2go-mongo` on the server. This is the copy that survives losing the `db` reservation.

Neither passes the password as an argument; mongodump reads it from a temporary file. A dump is named `howl2go-<UTC time>.archive.gz` only once it is complete. A dump is taken while the backend keeps writing and isn't a snapshot of one moment, so a cart written during it may refer to a change the dump missed; MongoDB runs as a single server here, which has no oplog to make a consistent dump from. To check them:

```bash
ssh -t "$VCL_USER@<db-vm-ip>" 'sudo ls -l /var/backups/howl2go-mongo; systemctl list-timers howl2go-mongo-backup.timer'
ssh -t "$VCL_USER@<server-vm-ip>" 'sudo ls -l /var/backups/howl2go-mongo; sudo k3s kubectl get cronjob,jobs -n production -l app.kubernetes.io/component=mongo-backup'
```

**Restoring onto a new `db` host.** First copy the newest server dump somewhere outside `/var/backups/howl2go-mongo`: the server's nightly copy keeps only the newest 7 and doesn't care which host they came from, so after a week on the new host the old host's data is gone. Then run the playbook with the new reservation in `db`. That creates a new password, points `MONGODB_URI` at the new host and seeds an empty menu. Then copy the newest server dump across and restore it:

```bash
dump=howl2go-<UTC time>.archive.gz   # from the ls above
ssh -t "$VCL_USER@<server-vm-ip>" "sudo install -o \$USER -m 600 /var/backups/howl2go-mongo/$dump ~/"
scp -3 "$VCL_USER@<server-vm-ip>:$dump" "$VCL_USER@<db-vm-ip>:"
ssh -t "$VCL_USER@<db-vm-ip>" "sudo howl2go-mongo-restore ~/$dump && rm ~/$dump"
ssh "$VCL_USER@<server-vm-ip>" "rm ~/$dump"
```

`howl2go-mongo-restore` checks the archive is complete and restores it into a separate `howl2go_restore_check` database first, so a dump that can't be read stops there with `howl2go` left as it was. It then replaces each collection in the dump (`--drop`) and drops the check copy, so the seeded menu is replaced by the saved one with its original IDs and saved carts keep working. A collection that isn't in the dump is left as it is. To restore on the same host after a bad write, use a dump from `/var/backups/howl2go-mongo` on the `db` host directly.

## Monitoring

The server also gets the monitoring stack from `monitoring/` (Prometheus, Grafana and Alertmanager; see `monitoring/README.md`), at the end of the cluster play and under the same production lock, so a monitoring upgrade never lands in the middle of a release's SLO gate:

- Helm `v4.3.1` is downloaded from `get.helm.sh`, checked against its SHA-256 (`roles/monitoring/defaults/main.yml`) and unpacked into `/opt/howl2go/helm-v4.3.1`. It isn't put on the `PATH`.
- `monitoring/install.sh` runs when the committed `monitoring/` directory or the Helm version differs from the last install, recorded in `/opt/howl2go/monitoring-installed`, when the `monitoring` release isn't deployed, or when the Grafana password differs from Grafana's current password. Each run of `install.sh` makes a new Helm revision, so a rerun of the same commit doesn't run it.
- The Grafana password is required, from `vault_grafana_admin_password` in the vault file or `GRAFANA_ADMIN_PASSWORD` on the controller, and gives Grafana the same `admin` password on every reservation (at least 12 letters and digits; `monitoring/README.md` explains why). The play checks it before changing any host, whenever the server is in the run, and stops if it's missing or invalid. A changed value updates the Secret and restarts Grafana. It isn't logged: the playbook hands the password to `install.sh` on stdin, not in a command line, and hides the task's output, so if the install fails, rerun `monitoring/install.sh` on the server to see its error.
- The run then waits up to 3 minutes for every active Prometheus target to be up and fails otherwise, since a target that is down is data the release gate can't read.

To reach Grafana from your machine, forward it over SSH (VCL only lets your machine reach port 22):

```sh
ssh -L 3001:localhost:3001 "$VCL_USER@<server-vm-ip>" 'sudo kubectl port-forward -n monitoring svc/monitoring-grafana 3001:80'
```

Then open http://localhost:3001 and log in as `admin`.

## Deploy runner

The server also gets a GitHub Actions runner labelled only `deploy`, which the release workflows deploy from, since the CI runner can't reach the cluster's API:

- Runner `2.338.2` is downloaded from `actions/runner`'s releases, checked against its SHA-256 (`roles/runner/defaults/main.yml`) and run by the `howl2go-runner` service as the `howl2go-runner` user, with a copy of the cluster's kubeconfig in that user's home.
- To register it, put a token that can administer this repository's runners in the vault as `vault_github_admin_token` (or set `GITHUB_ADMIN_TOKEN`, which wins, as above). Make it a fine-grained token limited to this repository with only "Administration: read and write" and a short expiry, since anyone who opens the vault gets it. When it expires, make a new one and replace it with `ansible-vault edit`.
  The playbook uses it on the controller only, to ask GitHub for a one-hour registration token, which reaches `config.sh` on stdin. Neither is logged or put in a command line. The run then waits for the runner to show online in the repository. Without the token, the run skips registration and says so; a runner that is already registered keeps running.
- Every reservation registers under the name `howl2go-deploy`. Before registering, the run deletes any runner with that name from the repository, which disconnects a previous reservation's runner that's still running, so jobs go only to the new server. `config.sh --replace` isn't used, because it keeps the old runner's session and the old server keeps taking the jobs. Two reservations provisioned at once would take it from each other.
- Any branch's workflow can ask for the `deploy` label, so before each job a check (`roles/runner/files/check-job.sh`) fails every job that isn't `production.yml` from `main` or `release-branch.yml` from a `release/` branch. Anyone who can push a `release/` branch can still change what `release-branch.yml` runs there.

## Repeat and record idempotency

Run the same command with the same commit and VM, saving the output to `/tmp/howl2go-provision-second.log`. Compare the recap and record the two `real` times. The second run should report `changed=0` and `failed=0`; do not call it idempotent until the actual VM output confirms this. Temporary controller archive creation/removal and read-only checks do not count as target changes.

Run one playbook at a time against the same hosts. The production lock is taken after the source is copied to each node, so two runs started together can still both copy it; the second then stops at the lock and changes nothing else.

Images are rebuilt when the deployed commit changes. `deploy.sh` runs with `IMAGE_TAG` set to that commit, so staging rolls to the new images, and a rerun of the same commit leaves the pods alone. The run fails if either staging Deployment names any other image. The successful revision is written to `/opt/howl2go/deployed-revision` only after the application checks pass. After manually resetting Docker or K3s's image store, remove that marker before rerunning. Check mode is unsupported because it cannot validate a cluster that has not been provisioned.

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
bash -n deploy/ansible/files/firewall.sh
bash -n deploy/ansible/roles/mongo/files/mongo.sh
bash -n deploy/ansible/roles/mongo/files/backup.sh
bash -n deploy/ansible/roles/mongo/files/restore.sh
python3 -m unittest discover -s deploy/ansible/tests -v
```

The local tests cover image build/export/import failures, repeat runs, missing source, scoped firewall transactions, the database container and firewall scripts, and backend readiness responses without using Docker or changing a cluster. Readiness tests use Node.js when installed and are skipped otherwise. These checks do not prove VCL provisioning works. Record the VM image, CPU/RAM/disk, Git commit, K3s version, both play recaps, timing and HTTP results when testing on VCL.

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

Raw local logs are `/tmp/howl2go-vcl-first.log`, `/tmp/howl2go-vcl-corrected.log`, `/tmp/howl2go-vcl-final-first.log` and `/tmp/howl2go-vcl-final-second.log`. These are temporary files, not committed artifacts. At that point, a successful clean-VM run of the corrected role, reboot behavior and Groq-backed search remained unverified; no Groq key was supplied. See the later trial below for subsequent results. The successful times above must not be reported as provisioning times from a blank VM.

The MongoDB volume survives pod replacement within the reservation, but expires with the VM. Production deployment, runner registration, monitoring installation and the separate recovery/readiness-failure demonstration are outside this playbook.

### VCL results, 2026-11-11

A new reservation used Ubuntu 24.04.5 amd64, kernel `6.8.0-149-generic`, 4 CPUs, 7.8 GiB RAM and initially 78 GiB free disk, with passwordless sudo and no Docker or K3s installation. The resulting platform used K3s `v1.37.2+k3s1`; the application containers used Node.js 22.23.5.

The initial combined revision `615c98c9d0fa9d9201595009b470cd360a4678b4` included current staging, PRs #48/#58 and the internal backend readiness check. It failed after 89.89 seconds because the node became Ready before the CoreDNS Deployment existed. `rollout status` returned NotFound immediately. The role now waits for DNS/storage Deployment creation before checking their rollouts.

The corrected isolated revision `2d25c2472bf7d02b2d986aa197547a43223e4381` added that wait. These were local integration commits, not published PR commits.

| Run | Elapsed | Recap | Interpretation |
| --- | --- | --- | --- |
| Fresh-VM attempt | 89.89 s | `ok=23 changed=10 failed=1` | Failed on CoreDNS creation race; retained diagnostics |
| Corrected recovery | 400.59 s | `ok=37 changed=5 failed=0` | Reused the installed platform and built/imported application images |
| Same revision, repeated | 127.67 s | `ok=35 changed=0 failed=0` | Idempotency confirmed on this reservation |

The frontend returned HTTP 200 through ingress, both application Deployments reached 2/2 ready replicas, MongoDB reached 1/1, its PVC was Bound, and the seed Job completed with 1,146 menu items. The Secret, PVC and seed Job retained their UIDs and resource versions across the repeated deployment; secret contents were not read.

A bounded API smoke check passed 15 requests through backend Service DNS, covering readiness, missing-body validation, authentication/profile, session persistence, cart add/read/update/remove and invalid input without cart changes. It used a temporary account and cleaned up only its own account/cart/session data. Unit suites were not pointed at staging.

A reboot changed the boot ID and restored Docker, K3s and the pod firewall service without manual repair. The first Service request timed out during startup even though early rollout status still reflected pre-reboot readiness. After the actual backend probes recovered, the same 15 API checks passed and all 1,146 menu items remained. The Secret, PVC and seed Job UIDs were preserved. These spot checks do not measure a recovery-time SLO.

Real Chrome access through the HTTP staging hostname confirmed a separate frontend limitation: registration and login returned 200, but Secure authentication cookies were not stored and the profile request returned 401. Browser authentication needs HTTPS or a deliberate frontend staging cookie policy; PR #48 fixes backend cart cookies, not these frontend authentication cookies. The removed generic proxy returned 404.

A separate low-priority hostless ingress was later added manually to this reservation for direct-IP demonstration access. It is not part of this playbook or its idempotency result. The committed ingress continues to require `staging.howl2go.test`.

Raw controller logs are `/tmp/howl-vcl-152-7-179-29-first.log`, `/tmp/howl-vcl-152-7-179-29-recovery.log`, `/tmp/howl-vcl-152-7-179-29-repeat.log`, `/tmp/howl-vcl-api-smoke.log`, `/tmp/howl-vcl-browser-result.json`, `/tmp/howl-vcl-post-reboot-api.log` and `/tmp/howl-vcl-post-reboot-api-retry.log`. These are temporary local artifacts, not files bundled with the repository. Copy them to durable storage when retaining evaluation evidence.

A successful fresh-VM run of the final corrected role remains unverified. Do not report the recovery time as a blank-VM provisioning time. Groq-backed search, monitoring installation, load/capacity testing and release gating were not validated in this trial. Existing cart issues #63–#65 remain outside these sequential smoke checks.

After the provisioning trial, the existing local Groq credential was explicitly authorized for staging and copied into the existing Secret without changing the other fields. The backend was restarted. The reported `100 calorie burger` query then returned HTTP 200 with `success: true` and `relaxed: true`: no exact match satisfied the calorie limit, so the response offered alternatives. This manual configuration and single-query check are separate from the provisioning timings above.

### VCL results, 2026-11-12

These runs checked the review fixes on a blank Ubuntu 24.04 amd64 reservation with 4 CPUs, 7 GiB RAM and passwordless sudo. Revision A was `324219f` plus the review fixes. Revision B was a throwaway local commit that set the backend Service `targetPort` to `4001`; it was never pushed.

| Run | Elapsed | Recap | Interpretation |
| --- | --- | --- | --- |
| Blank VM, revision A | 481.40 s | `ok=38 changed=16 failed=0` | Fresh provisioning, including the frontend-to-Service readiness check |
| Same revision, repeated | 141.75 s | `ok=36 changed=0 failed=0` | Idempotency confirmed |
| `.extracted` and `frontend.yaml` deleted | 55.69 s | `ok=37 changed=2 failed=0` | The missing marker forced re-extraction and restored the file |
| Revision B | 69.40 s | `ok=36 changed=6 failed=1` | Rollouts and ingress passed; the frontend-pod probe failed with `ECONNREFUSED` on the Service IP. `deployed-revision` was removed |
| Back to revision A | 71.52 s | `ok=38 changed=4 failed=0` | Images were rebuilt instead of trusting the earlier marker; Service `targetPort` returned to `http` |

The partial extraction was simulated by deleting files, not by interrupting a transfer. The frontend ingress check alone did not detect revision B's unreachable backend.

### VCL results, 2026-11-12, two nodes

Two Ubuntu 24.04.5 reservations on the shared private subnet, one in `server` and one in `agents`, ran revision `f76f11c` with K3s `v1.37.2+k3s1`.

| Run | Elapsed | Recap (server / agent) | Interpretation |
| --- | --- | --- | --- |
| First run | 683.83 s | `ok=42 changed=18 failed=0` / `ok=27 changed=18 failed=0` | Both nodes Ready; the agent joined over the private interface |
| Same revision, repeated | 158.17 s | `ok=40 changed=0 failed=0` / `ok=26 changed=0 failed=0` | Idempotency confirmed on both nodes |

Staging returned HTTP 200 through ingress after both runs, with pods placed on both nodes.

**Losing the agent node.** K3s was stopped on the agent with `k3s-killall.sh` while a probe on the server requested the frontend through ingress and backend readiness through its Service twice a second.

| Time after the kill | Frontend | Backend | Cause |
| --- | --- | --- | --- |
| 6 s | down | down | Traefik's only replica and MongoDB were on the agent |
| about 40 s | down | down | The agent was marked NotReady |
| 372 s | 200 | down | After the default 300 s toleration, Traefik and the frontend were rescheduled on the server |
| end of probe, 459 s | 200 | down | MongoDB stayed Pending: its local-path volume is tied to the agent |

Out of 342 probes, 138 frontend and 302 backend requests failed. The backend recovered only after the agent was restarted. Pods that moved to the server stayed there.

The same test was repeated against production. It was deployed by hand with `scripts/release/setup-production.sh`, with its database on a third reservation outside the cluster, and all four slot pods were on the agent. Traefik was on the server. Requests failed from the kill until 351 s (backend) and 353 s (frontend). Both slots then came back on the server without manual steps. The database host and production Secret were set up manually and are not part of this playbook.

A second node does not make the app more available yet. The outage is mostly the 300 s eviction wait, plus single replicas of Traefik and the production slots and replicas that are not spread across nodes; #90 tracks those. Staging's backend also depends on the node holding MongoDB's volume; #91 tracks a database host outside the cluster. Losing the server, the only control-plane node, was not tested.

### VCL results, 2026-11-12, database host

The two nodes above plus a third Ubuntu 24.04.5 reservation in `db` ran revision `d14a096`. The `db` host already had MongoDB in a container with a published port and a hand-added INPUT rule tagged `howl2go-mongo` without a node list, from the production test above.

| Run | Elapsed | Recap (db / server / agent) | Interpretation |
| --- | --- | --- | --- |
| First run | 328.30 s | `changed=7` / `changed=8` / `changed=5`, all `failed=0` | New revision rebuilt the images; MongoDB moved to host networking, the firewall rule was replaced, and production was seeded |
| Same revision, repeated | 74.51 s | `changed=0` on all three, `failed=0` | Idempotency confirmed |

Checked after the first run:

- The container has no published ports, `mongod` listens only on the private IP and 127.0.0.1, and Docker has no NAT rule for 27017.
- Only the new rule remains in INPUT; the hand-added one was removed because it carried the `howl2go-mongo` tag.
- A query without credentials is refused.
- The seed Job ran on the agent, so both nodes reach the database through the rule; production and staging returned HTTP 200.
- The password and URI do not appear in either run's output.

Not tested: a connection from a VCL address outside the node list, since no such host was available, and a run against a blank `db` reservation.

### VCL results, 2026-11-12, replicas spread across nodes

The same three reservations ran revision `d660b8b`. Traefik runs 2 replicas, the frontend, backend and each production slot run 2 replicas required on different nodes, and pods on a lost node are replaced after 30 s. The playbook created the Traefik change and updated staging. The four production slot Deployments were then applied by hand with `kubectl apply`, since `setup-production.sh` leaves existing slots alone; their image and version label matched the running pods.

Before the test, every component had one replica on each node. One production frontend request returned 504 straight after the production rollout; the next ten returned 200.

**Losing the agent node, repeated.** K3s was stopped on the agent with `k3s-killall.sh` while a probe on the server checked the staging and production frontends through ingress and both backends' readiness through their Services, about once a second. Each failed request is a 2 s timeout.

| | Failed after the kill | Failures between | Before #90 |
| --- | --- | --- | --- |
| Staging frontend | 8 of 410 | 7 s and 53 s | down until 372 s |
| Production frontend | 6 of 410 | 7 s and 50 s | down until 353 s |
| Production backend | 3 of 410 | 20 s and 50 s | down until 351 s |
| Staging backend | 409 of 410 | throughout | down throughout |

The remaining failures fall inside the window before the agent was marked NotReady, when the Services still sent some requests to its pods. Replacement pods started on the server after the 30 s toleration. The staging backend stays down because staging's MongoDB volume is on the agent; production uses the database host.

After the agent was restarted it became Ready and the staging backend recovered, but every application and Traefik pod stayed on the server. Kubernetes does not move running pods back, so the cluster has no spread again until pods are recreated, for example by the next rollout. Losing the server, the only control-plane node, was not tested.

### VCL results, 2026-11-13, joining and losing an agent

Revision `a3c0270` ran against a server provisioned earlier that day and a second Ubuntu 24.04.5 reservation joining as an agent.

| Run | Elapsed | Recap (server / agent) | Interpretation |
| --- | --- | --- | --- |
| Agent joins | 424.46 s | `changed=8` / `changed=16`, both `failed=0` | The agent joined on its private IP and the run waited for both inventory nodes by name; both staging pods were scheduled on the agent |
| Agent stopped, server-only inventory | 300.81 s | `changed=2`, `failed=0` | The run passed with the old agent NotReady; the firewall node list dropped the agent. `deploy.sh` waited until the pods on the lost node were evicted and replaced on the server |

Deleting the stale node afterwards with `sudo k3s kubectl delete node` removed its two Terminating pods within a minute.

### VCL results, 2026-11-13, blank database host

Two blank Ubuntu 24.04.5 reservations ran revision `f390278`, and the last three runs a docs-only commit after it: one in `server` and one in `db`, with no agent.

| Run | Elapsed | Recap (db / server) | Interpretation |
| --- | --- | --- | --- |
| First run | 1148.56 s | `changed=10` / `changed=22`, both `failed=0` | K3s installed, images built, `mongo:4.4` pulled on a host without it, production created on the blue slots and seeded |
| Same revision, repeated | 194.98 s | `changed=0` on both, `failed=0` | Idempotency confirmed |
| `MONGODB_URI` removed from the production Secret | 107.89 s | `changed=0` / `changed=2`, both `failed=0` | The Secret was patched, not created, and the backend slots restarted; the key is back |
| Idle `backend-green` set to a missing image | 104.52 s | `changed=0` on both, `failed=0` | The run waited only for the live blue slots while green was in `ImagePullBackOff`; green was rolled back afterwards |
| `mongo:4.4` removed from the `db` host and Docker Hub blocked in its `/etc/hosts` | 333.49 s | `changed=0` / `changed=6`, both `failed=0` | The running container already matched, so nothing was pulled; the server rebuilt its images for a docs-only commit |
| Same, with `-e mongo_image=mongo:4.4.29` | 87.46 s | `failed=1` on `db` | The pull failed in "Start MongoDB" and the run stopped before production; the container kept its ID, start time and `mongo:4.4` image |
| Docker Hub unblocked, container stopped | 110.75 s | `changed=1` / `changed=0`, both `failed=0` | `mongo:4.4` was pulled and the container replaced; production's seed was skipped because the volume still held the menu |

The node wait found the single server node by name, and the database password appears in none of these runs' output.

Not tested: an agent node together with a `db` host; the agent runs are recorded above.

### VCL results, 2026-11-14, production on a commit tag

Two blank Ubuntu 24.04.5 reservations, one in `server` and one in `db`. The first run used `9c922ed`, from before production was pinned, so production started the way older deployments did: all four slots on `:dev`, seeded by the old import. A user then put a menu item in their cart through the live backend, and the later runs checked that the cart still resolved.

| Run | Elapsed | Recap (db / server) | Interpretation |
| --- | --- | --- | --- |
| `9c922ed` on blank reservations | 729.73 s | `changed=10` / `changed=22`, both `failed=0` | Production created on `:dev` and seeded |
| `debd4e5` against that production | 307.12 s | `changed=1` / `failed=1` | Stopped at the moving-tag check, naming all four slots, before any production change: the Secret's resourceVersion, every slot's generation and the seed Job were unchanged. The db change was the new firewall script file; the rule itself was not rewritten |
| Release, by hand | — | — | `deploy-candidate.sh` and `switch-slot.sh` put the commit's image on green for both components and switched to it. Releasing it again was a no-op ("already live"), so the idle blue slots stayed on `:dev` as the rollback copy, which is why the error message says to delete idle ones |
| Idle blue slots deleted, `79edd26` (later amended to correct one comment, now `4d27e10`) | 184.45 s | `changed=0` / `changed=8`, both `failed=0` | Blue was recreated on `79edd26`. Both backend slots took the Secret-version restart, and live green kept its released image |
| Same revision, repeated | 68.41 s | `changed=0` on both, `failed=0` | Idempotency confirmed |

The cart resolved to the same item after every run and after the switch.

### VCL results, 2026-11-14, an added agent, hand edits, cut-off runs and a leftover seed

The production reservations above plus one Ubuntu 24.04.5 agent reservation, so three hosts: `server`, `agents` and `db`. The runs used throwaway integration commits that combined this branch with the staging image-tag and menu-import branches. A user's cart was checked after every step.

| Run | Elapsed | Recap (db / agent / server) | Interpretation |
| --- | --- | --- | --- |
| Agent added to the inventory | 733.40 s | `changed=3` / `changed=18` / `changed=8`, all `failed=0` | The agent joined. The database rule went from the server's address alone to `{ 10.40.128.208, 10.40.129.86 }` |
| Same revision, repeated | 166.22 s | `changed=0` on all three | Idempotency confirmed with an agent |
| Rule edited by hand to also open port 22, keeping its comment | 67.97 s | `changed=1` / `changed=0` / `changed=0` | The rule was replaced with the expected one |
| Same revision, repeated | 75.59 s | `changed=0` on all three | Idempotency confirmed |
| New revision, run cut at 45 s, during "Build and import images" | cut | — | Staging stayed on the previous revision |
| Same revision, run again | — | `changed=0` / `changed=2` / `changed=3`, all `failed=0` | Finished what the cut run started |
| Same revision, repeated | — | `changed=0` on all three | Idempotency confirmed |
| New revision, run cut at 110 s, at "k3s : Enable the firewall rules across reboots" | cut | — | Staging stayed on the previous revision |
| Same revision, run again | — | `changed=0` / `changed=5` / `changed=6`, all `failed=0` | Finished what the cut run started |
| Same revision, repeated | — | `changed=0` on all three | Idempotency confirmed |
| New revision | 298.50 s | `changed=0` / `changed=5` / `changed=6`, all `failed=0` | Staging rolled. The database container matched, including its `howl2go-mongo` data volume, so it kept running; production's seed was skipped |
| Same revision, repeated | 72.36 s | `changed=0` on all three | Idempotency confirmed |
| `menu-seed-pending` ConfigMap created by hand, as a cut-off seed leaves it | 79.94 s | `changed=0` / `changed=0` / `changed=4`, all `failed=0` | The seed ran again on the live image and removed the marker: `1146 items, 0 inserted, 0 updated, 0 deleted` |
| Same revision, repeated | 69.80 s | `changed=0` on all three | Idempotency confirmed |

Production's Secret, slots and menu item IDs were unchanged throughout, and the cart resolved to the same item after every run.

Not tested on VCL: a database container whose data is outside the `howl2go-mongo` volume, since that would mean replacing the live database. The script tests cover it.

### VCL results, 2026-11-14, staging on the commit tag without `:dev`

Revision `be8b0f2` ran against the two reservations from the "production on a commit tag" runs above. Before it, staging ran `:dev` images built from a throwaway test commit (#94 merged with the menu import branch), live production green ran `debd4e5` and idle blue ran `79edd26`.

| Run | Elapsed | Recap (db / server) | Interpretation |
| --- | --- | --- | --- |
| New revision | 274.33 s | `changed=0` / `changed=6`, both `failed=0` | Images built and imported under `be8b0f2` only; staging's backend and frontend rolled to `howl2go-*:be8b0f2…` with a matching `version` label |
| Same revision, repeated | 68.85 s | `changed=0` on both, `failed=0` | Staging stayed on the commit; idempotency confirmed |

Production kept `debd4e5` on green and `79edd26` on blue, and a cart created earlier still resolved.

### VCL results, 2026-11-15, existing slots and Traefik brought to the repository's settings

The server, agent and `db` reservations from the runs above. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#131 to #136), so the recap counts cover all of them. The cluster had been built before replicas were spread across nodes: each production slot had 1 replica, Traefik had 1, and the backend was live on green and the frontend on blue.

| Run | Elapsed | Recap (server / agent / db) | Interpretation |
| --- | --- | --- | --- |
| First run on the old cluster | 760.26 s | `changed=14` / `changed=6` / `changed=9`, all `failed=0` | All four slots went to 2 replicas on different nodes and Traefik to 2 replicas. Each slot kept its image and `version` label, and both Services kept their live slot |
| Repeated | 250.92 s | `changed=0` on all three, `failed=0` | Idempotency confirmed |
| After `kubectl scale deployment backend-blue --replicas=1` and deleting the `traefik` HelmChartConfig | 242.83 s, then 154.92 s | Traefik task `changed`, then the production setup task `changed` | The Traefik config was back after the first run. That run was stopped before production on purpose (a held production lock, #133); the next one returned `backend-blue` to 2 replicas |

Not tested on VCL: a slot whose `imagePullSecrets` or tolerations had been edited. The script tests cover them.

### VCL results, 2026-11-16, fresh builds and the monitoring round trip

Four new reservations: server, agent, `db` and a spare. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#173 to #177), so the recap counts cover all of them. The first round used that commit before the fixes added the same day. During the second round VCL re-provisioned the server reservation as a blank VM and the agent became unreachable, so the cluster was rebuilt from blank VMs (the server and two new agents) against the existing `db` host, on the commit with all the fixes.

| Run | Elapsed | Recap | Interpretation |
| --- | --- | --- | --- |
| First build from blank server, agent and `db` | 742.88 s | `failed=0` on all three | |
| Repeated | 163.62 s | `changed=0` on all three | Idempotency confirmed |
| After `monitoring/install.sh` (Helm 3.19.0, 59.91 s) | 175.78 s | `changed=0` on all three | The Traefik HelmChartConfig kept its resourceVersion and values, so the monitoring install and the playbook don't undo each other |
| Rebuild: blank server and two new agents, existing `db` host | 1018.32 s | `failed=0` on all four | Each production slot's two replicas ran on different nodes. `howl2go.test` and `staging.howl2go.test` answered 200 |
| Repeated | 242.50 s | `changed=0` on all four | |
| After `monitoring/install.sh` on the rebuilt cluster (77 s) | 243.88 s | `changed=0` on all three | Same round trip, on the fixed commit |

Draining one of the three nodes kept production answering 200, and each slot stayed spread over the two nodes left.

Not tested on VCL: a slot whose `imagePullSecrets` or tolerations had been edited. The script tests cover them.

### VCL results, 2026-11-15, firewall rules from the inventory

The server, agent and `db` reservations from the runs above. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#131 to #136), so the recap counts cover all of them. The cluster had been built before replicas were spread across nodes: each production slot had 1 replica, Traefik had 1, and the backend was live on green and the frontend on blue.

- **First run:** each host ended with one rule, tagged with the sorted node list (`howl2go-peers 10.40.128.220,10.40.131.29` on the nodes, `howl2go-mongo …` on the `db` host). A repeat run reported `changed=0` on all three hosts.
- **Stale rules:** a rule tagged `howl2go-peers 10.9.9.9` added by hand on the agent, and one tagged `howl2go-mongo 10.9.9.9` on the `db` host, were both removed by the next run (`changed=1` on each host), and the correct rules stayed.
- **`--limit` without the agent:** a run limited to the server and the `db` host kept both node addresses in the server's rule and in the MongoDB rule, with `changed=0` for the firewall tasks.

Not tested on VCL: a reboot of a node, and an inventory with a node removed. The script tests cover a shorter node list.

### VCL results, 2026-11-16, reboots and a removed node

Four new reservations: server, agent, `db` and a spare. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#173 to #177), so the recap counts cover all of them. The first round used that commit before the fixes added the same day. During the second round VCL re-provisioned the server reservation as a blank VM and the agent became unreachable, so the cluster was rebuilt from blank VMs (the server and two new agents) against the existing `db` host, on the commit with all the fixes.

- **Reboot:** the agent and the `db` host were rebooted. The tagged rules on both were identical afterwards, MongoDB came back, the backend pods were ready again within 30 s of the hosts returning, and the next run reported `changed=0` (177.54 s).
- **Rebuild:** the MongoDB rule on the `db` host still named the agent that had gone (`10.40.131.29`). The first run on the new nodes replaced it with the three new addresses.
- **Node removed:** before the run, the node to be removed could connect to the server's 6443 and 10250 and to MongoDB's 27017. It was drained, then the playbook ran with an inventory without it: `failed=0` and `changed=2` on each host, all from the firewall tasks. No rule on any host named the removed node afterwards, and it could no longer connect to 6443 or 10250 on either remaining node, or to 27017. After its `k3s-agent` was stopped and the node deleted, the next run reported `changed=0` (240.79 s), and production, staging and preview answered 200.

### VCL results, 2026-11-16, a node deleted before the run

The same reservations, with the server, two agents and the `db` host, on the combined commit with all five production-safety changes (#173 to #177, `a8e8a89`), so the recap counts cover all of them.

- **Node deleted before the run:** the agent to be removed could connect to the server's 6443 and 10250 and to MongoDB's 27017. Before any run it was drained, its `k3s-agent` stopped and disabled, and the node deleted from the cluster; production, staging and preview still answered 200, with the pods on the two remaining nodes. A run with an inventory without it reported `failed=0` and `changed=2` on each remaining host, all from the firewall tasks. Both nodes' peer lists and the MongoDB rule named only the two remaining nodes, and the removed node could no longer connect to 6443, 10250 or 27017. The next run reported `changed=0`.
- **Rejoined:** a run with the node back in the inventory started its `k3s-agent`, the node became Ready, and the firewall tasks on the other three hosts added it back. The next run reported `changed=0` on all four hosts, and production, staging and preview answered 200. Production's pods stayed on the other two nodes, as described in "replicas spread across nodes".

### VCL results, 2026-11-15, backups and a restore

The server, agent and `db` reservations from the runs above. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#131 to #136), so the recap counts cover all of them. The cluster had been built before replicas were spread across nodes: each production slot had 1 replica, Traefik had 1, and the backend was live on green and the frontend on blue.

- **First run:** the MongoDB container was replaced by the pinned `mongo:4.4.30` image with its data intact (1146 menu items afterwards, and a dump of the same size as one taken by hand before the run), and the run took the first dump on the `db` host: one 39 695 byte `howl2go-<UTC time>.archive.gz` in a root-only directory, with the timer waiting for 03:00 UTC.
- **Server copy:** a Job created from the `mongo-backup` CronJob completed in 98 s (most of it the first image pull) and wrote a 39 701 byte dump to the server, which passed `gzip -t`.
- **Restore:** with all 1146 menu items deleted and a collection added by hand, `howl2go-mongo-restore` on the newest dump brought back 1146 items with the same first `_id`, and left the hand-added collection alone. The backend's readiness check answered 200 afterwards.
- **Restore from the server copy after losing the database:** with a test user and a test cart added, a new server dump was taken, the whole `howl2go` database was dropped, and the dump was copied across and restored with the commands above. The menu (1146 items, same first `_id`), the user and the cart were back, and readiness answered 200.
- **Bad input:** a missing file and a dump cut to 1000 bytes were both refused with exit code 2, and the database was unchanged.
- A repeat run reported `changed=0` on all three hosts.

Not tested on VCL: the timer firing by itself at 03:00 UTC, the 7-dump limit, and a restore onto a new `db` reservation (the database was dropped on the same host instead).

### VCL results, 2026-11-16, retention, a new `db` host and overlapping backups

Four new reservations: server, agent, `db` and a spare. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#173 to #177), so the recap counts cover all of them. The first round used that commit before the fixes added the same day. During the second round VCL re-provisioned the server reservation as a blank VM and the agent became unreachable, so the cluster was rebuilt from blank VMs (the server and two new agents) against the existing `db` host, on the commit with all the fixes.

First round:

- **Retention:** of 9 dumps, the newest 7 were kept, all passing `gzip -t`, with no temporary file left. systemd refuses more than 5 starts of the service within 10 s, so a burst of manual starts needs pauses.
- **Restore onto a new `db` reservation:** a test user and cart were added on the first `db` host and a dump taken. The playbook then moved production to the spare reservation (new MongoDB, new password, `MONGODB_URI` updated, menu seeded). Restoring the dump there brought back the original menu IDs, the user and the cart. The backend's own login read them, and readiness answered 200.
- **Restore twice:** restoring the same dump twice in a row left `dbHash` unchanged each time.
- **Reboot of the `db` host:** the container and the timer came back, and the data was intact.

Second round, with the per-run temporary file:

- **Overlapping backups on the `db` host:** `systemctl start howl2go-mongo-backup.service` and 8 direct runs of `howl2go-mongo-backup` started together. All 9 succeeded, no temporary file was left, and every archive passed `gzip -t`. All 9 finished in the same second and so wrote the same name; each rename replaced a complete dump with another complete one.
- **Retention with the script:** 9 runs a second apart into a scratch directory with a limit of 7 kept the newest 7.
- **Two Jobs from the `mongo-backup` CronJob at once:** both completed, the dump passed `gzip -t`, and no temporary file was left.

Not tested on VCL: the timer and the CronJob firing at their real times, 03:00 and 03:30 UTC (see the next section for both firing at moved times).

### VCL results, 2026-11-16, the schedules firing and a damaged dump

The same reservations, later that day, on a throwaway commit combining #173 to #177 with the restore check.

- **The timer by itself:** with `OnCalendar` in the installed timer edited by hand to 21:54 UTC, it fired at 21:54:02 and wrote `howl2go-20261116T215403Z.archive.gz` (40 250 bytes), which passed `gzip -t`. The next playbook run put the timer file back, and `systemctl list-timers` showed the next run at 03:00 UTC.
- **The CronJob by itself:** with its schedule patched to `55 21 * * *`, the CronJob created a Job at 21:55:00 that completed and wrote `howl2go-20261116T215500Z.archive.gz` on the server, passing `gzip -t`. The next playbook run set the schedule back to `30 3 * * *`.
- **A damaged dump inside a valid gzip:** the newest dump was unpacked, cut to two thirds (276 807 of 415 211 bytes) and packed again, so it passed `gzip -t`. `howl2go-mongo-restore` stopped with exit code 1 and "the howl2go database was left as it was": the menu (1146 items), its IDs and the user count were unchanged, and no `howl2go_restore_check` database was left. The whole dump then restored with exit code 0, with the same counts and IDs and no check database left.
- **Run from a script on stdin:** the first version of the check read the caller's stdin while dropping the check copy, which swallowed the rest of a script fed through `ssh … bash -s`. The fixed version ran the same script to the end.

Not tested on VCL: the timer and the CronJob firing at 03:00 and 03:30 UTC, and a dump with damage that still parses (the archive format has no checksum, so such a dump would restore).

### VCL results, 2026-11-15, the limited database user

The server, agent and `db` reservations from the runs above. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#131 to #136), so the recap counts cover all of them. The cluster had been built before replicas were spread across nodes: each production slot had 1 replica, Traefik had 1, and the backend was live on green and the frontend on blue.

- **First run:** the `howl2go_app` user was created with only `readWrite` on `howl2go`, its password in a root-only file on the `db` host. `MONGODB_URI` in `backend-secrets` changed from the root login to `howl2go_app`, and both backend slots restarted once and became ready.
- **Afterwards:** the backend's readiness check answered 200, the playbook's menu count, which now logs in as this user, passed, and a dump taken through `MONGODB_URI` completed.
- **What the login can do:** from a backend pod, with its own `MONGODB_URI`, counting the menu worked, and dropping another database, writing to another database, creating a user and listing users were each refused as `Unauthorized`.
- A repeat run reported `changed=0` on all three hosts, so the user and its password are left alone once they match.

Not tested on VCL: a changed or lost password file, and a blank `db` host. The role tests cover the first.

### VCL results, 2026-11-16, lost, edited and hand-changed credentials

Four new reservations: server, agent, `db` and a spare. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#173 to #177), so the recap counts cover all of them. The first round used that commit before the fixes added the same day. During the second round VCL re-provisioned the server reservation as a blank VM and the agent became unreachable, so the cluster was rebuilt from blank VMs (the server and two new agents) against the existing `db` host, on the commit with all the fixes.

First round:

- **Lost `app.env`:** the run generated a new password and updated the user and `MONGODB_URI`. All four backend pods were replaced and readiness answered 200. The old password was refused and the new one accepted.
- **Edited root `mongo.env`:** the run stopped at "Require MongoDB to accept the root credentials" with recovery instructions, the production play never started, and production was unchanged. With the original file back, the next run reported `changed=0`.
- **Blank `db` host:** both the first build and the move to a new reservation set the user up from scratch.

Second round, with the password and role check:

- **Password and role changed by hand:** as root on the `db` host, the user's password was set to a random value and a `read` role on `admin` was added. The password in `app.env` was refused, and a restarted backend slot couldn't become ready while its old pods kept serving. The next run reported `changed=1`, from the user task only, with no password in its output. Afterwards the password in `app.env` worked, the only role was `readWrite` on `howl2go`, the backend slot became ready, and the next run reported `changed=0`.
- **Server lost:** the credentials live on the `db` host, so the rebuild recreated `backend-secrets` from them. The existing password kept working, and nothing changed on the user.

### VCL results, 2026-11-15, the production lock

The server, agent and `db` reservations from the runs above. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#131 to #136), so the recap counts cover all of them. The cluster had been built before replicas were spread across nodes: each production slot had 1 replica, Traefik had 1, and the backend was live on green and the frontend on blue.

- **Normal runs:** the playbook took the `production-change` Lease before the production role and removed it afterwards. No Lease was left after a passing run, and a repeat run reported `changed=0`.
- **Lock held by someone else:** with the lock taken by hand as `manual-test`, a second `lock.sh acquire` and `rollback.sh backend production` both stopped with exit code 1 and named the holder and the expiry time. A playbook run failed at "Take the production lock" before any production task, left a slot that had been scaled to 1 replica as it was, and left the other holder's lock in place.
- **Release by the wrong holder:** `lock.sh release` as another holder changed nothing. After the real holder released it, the next playbook run passed.

Not tested on VCL: two runs started in the same second, and a lock that expires after 1800 s. The script tests cover both.

### VCL results, 2026-11-16, killed and concurrent runs

Four new reservations: server, agent, `db` and a spare. The runs used a throwaway integration commit that combined this change with the other production-safety changes (#173 to #177), so the recap counts cover all of them. The first round used that commit before the fixes added the same day. During the second round VCL re-provisioned the server reservation as a blank VM and the agent became unreachable, so the cluster was rebuilt from blank VMs (the server and two new agents) against the existing `db` host, on the commit with all the fixes.

First round:

- **Held lock:** with the lock taken by hand as `manual-test`, `deploy-candidate.sh`, `switch-slot.sh`, `slo-gate.sh` and `rollback.sh` each stopped with exit code 1 naming the holder (`slo-gate.sh` no longer takes the lock). Production was unchanged, and the lock stayed with its holder.
- **Expiry:** a lock taken with a 20 s duration blocked another holder before it expired and was taken over afterwards.
- **Same holder name:** a lock taken by hand with the name the playbook used, `ansible-playbook <commit>`, let a run straight through, and that run then released it. The playbook now names each run separately.

Second round, with a holder per run:

- **Killed run:** a run was killed with `SIGKILL` inside the production role, so its release step never ran, and the Lease stayed with that run for 1800 s. The next run failed only at "Take the production lock", with `changed=0` and production answering 200, and printed "production is locked by '<holder>' until <time> UTC. If that run is no longer going: kubectl delete lease production-change -n production". After that command the next run reported `changed=0` and removed its Lease.
- **Racing acquires:** in 5 rounds of two `lock.sh acquire production` calls started together, exactly one won each round (each side won at least once), and the other named the winner.
- **Two playbook runs started together:** one passed with `changed=0`. The other failed on the `db` host when both ran `systemctl daemon-reload` at once ("Transport endpoint is not connected"), and stopped with `changed=0` before the production play, so the lock wasn't contested.

Not tested on VCL: a run killed while it was writing to production (the kill landed during a read), and a lock that expires after the full 1800 s.

### VCL results, 2026-11-16, a run killed after the seed, and the lock from the start of the run

The same reservations, later that day. The first three runs used the combined commit with the lock still taken in the production play; the rest used the commit that takes it before the first change.

- **Killed after the seed loaded the menu:** a run was killed after its seed Job had loaded the menu and before it recorded the seed as finished, so the `menu-seed-pending` ConfigMap and the Lease were both left behind. The next run, started 25 minutes later, failed at "Take the production lock" naming that run and "until 22:19:31 UTC". Before failing, though, it had already changed 8 tasks on the other hosts and the server, such as the K3s agent joining and the firewall rules: the gap the next change closes.
- **Full 1800 s expiry:** a run started at 22:19:45, after the Lease ran out, took it over, seeded again because the marker was still there, and removed the marker and the Lease. The menu kept its 1146 items and their IDs, and a user added before the kill was still there. The next run reported `changed=0` on all four hosts.
- **Lock taken before the first change:** a normal run took the lock right after copying the source, before the K3s role, and passed in 392 s.
- **Lock held by someone else:** with the lock held by hand, the Traefik HelmChartConfig deleted (Traefik down to 1 replica) and the application user's `app.env` removed on the `db` host, a run stopped at "Take the production lock before changing any host" after 13 s with `changed=0` on all four hosts. The `db` play never started, Traefik stayed at 1 replica, `app.env` stayed missing, and the production Secret kept its version. `setup-production.sh` run by hand stopped the same way, and no Deployment changed.
- **After the lock was released:** a release by the wrong holder changed nothing; the real holder's release removed the Lease. The next run, under the lock, restored Traefik to 2 ready replicas, generated a new `app.env`, updated the user and `MONGODB_URI`, and restarted the backend slots, which became ready; the frontend answered 200 through ingress. The run after reported `changed=0` on all four hosts.
- **A failure in the `db` play:** with a wrong root password in `mongo.env`, the run stopped at "Require MongoDB to accept the root credentials", released the lock from the server in its rescue, and left no Lease. `changed=0` on all four hosts.
- **`setup-production.sh` on its own with the lock free:** it reported "0 created, 9 already existed, 0 updated", changed no Deployment and left no Lease.

Not tested on VCL: a release taking the lock over from a run whose step lasted longer than 1800 s (nothing renews the lock during a step; see `scripts/release/README.md`), and a failure in the cluster play after the lock was taken (the rescue is the same as the `db` play's).

### VCL results, 2026-11-16, the final run on the stack's commit

The same reservations, on `a8e8a89`, which differs from this commit only in the README results.

- **Run and repeat:** a run passed in 364 s, changing only the tasks for the new revision: copying the source, building and importing the images and recording the revision. The next run reported `changed=0` on all four hosts. Production, staging and preview answered 200, and every production slot had 2 ready replicas.
- **Removing and rejoining a node:** four more runs, recorded in "a node deleted before the run". All six runs exited 0, and none left the production Lease behind.

### VCL results, 2026-11-18, the monitoring stack from the playbook

Four reservations: the server, two agents and a `db` host. They were built from blank by an earlier commit, which released production as `0.4.0` from GHCR; monitoring was then installed by hand with `monitoring/install.sh` and Helm 3.19.0. Every node-exporter target was down with "no route to host", on the server too.

A first round, with an earlier version of this change, added the firewall rules and upgraded that release with Helm `v4.3.1`: 7 tasks changed on each agent and 13 on the server, including both rules on every node, and every target was up afterwards, node-exporter on all three nodes included. A repeat reported `changed=0`. The runs below are on this commit, which also brings the newer monitoring files from `dev`.

| Run | Elapsed | Recap | Interpretation |
|---|---|---|---|
| This commit | 389.50 s | 8 changed on the server, 5 on each agent, 0 on the `db` host | The new revision's images and staging, and `install.sh` for the changed monitoring files. The firewall rules were already in place. Every active Prometheus target was up |
| Repeat | 160.43 s | `changed=0` on all four | `install.sh` didn't run |
| With `GRAFANA_ADMIN_PASSWORD` set | 194.54 s | 1 changed, "Install or upgrade the monitoring stack" | The password differed from Grafana's, so `install.sh` updated the Secret and restarted Grafana. Logging in as `admin` with it returned 200, and with a wrong one 401 |
| Repeat with the same password | 355.75 s | `changed=0` on all four | |

The password appears in none of the run logs. Production stayed on its released `0.4.0` slots through all the runs.

These runs upgraded an existing release; the next section starts from blank.

### VCL results, 2026-11-18, a blank cluster, the password hand-off and runs without a `db` host

Four new blank reservations (server, two agents, `db` host), on this commit.

| Run | Elapsed | Recap | Interpretation |
|---|---|---|---|
| From blank, without `GRAFANA_ADMIN_PASSWORD` | 1219.69 s | 35 changed on the server, 18 on each agent, 17 on the `db` host | The playbook's first install of the monitoring stack, with nothing to hand over on stdin. Production, staging and preview answered 200, and every active Prometheus target was up: node-exporter 3/3, kubelet 9/9, backend 6/6, Traefik 2/2, the rest 1/1 or 2/2 |
| Repeat | 392.50 s | `changed=0` on all four | |
| With `GRAFANA_ADMIN_PASSWORD` set, at `-vvv` | 413.65 s | 1 changed, "Install or upgrade the monitoring stack" | A loop on the server read every process's arguments every 0.2 s: 1614 samples, none with the password. It had first caught a password placed in a test command's arguments. Logging in as `admin` with the password returned 200, and with a wrong one 401 |
| Repeat with the same password | 349.19 s | `changed=0` on all four | |
| No `db` host, with another holder's lock | 20.44 s | Failed at "Take the production lock before changing any host", `changed=0` | The Lease stayed with its holder |
| No `db` host, lock free | 152.89 s | `changed=0` on the three hosts | The run took the lock, and "Release the production lock when the inventory has no database host" released it |
| Repeat with all four hosts and the password | 367.17 s | `changed=0` on all four | Every target still up |

The password appears in none of the run logs, the `-vvv` one included, and no run left the production Lease behind.

Not tested on VCL: a target that stays down, which should stop the run after 3 minutes.

## Dedicated experiment VMs

For reproducible performance/recovery testing, use a separate single-host VCL
reservation with no production workloads. Select the mode explicitly on the first
provisioning run, from a committed checkout:

```bash
ansible-playbook -i "$VCL_HOST," -u "$VCL_USER" -K deploy/ansible/site.yml \
  --extra-vars '{"staging_deployment_mode":"experiment"}'
```

The playbook records the actual kube-system UID in the experiment namespace's
ownership annotation and checks it on repeat runs. First provisioning discovers
that UID after K3s starts; it is an ownership record, not an independent identity
pin. Verify the selected inventory host independently. For an existing cluster,
copy its independently verified kube-system UID into the optional extra var
`expected_cluster_uid`. Ansible passes that value unchanged to both its early
preflight and deployment, so a wrong pin fails instead of being replaced by a
freshly discovered value. For a standalone preflight, the corresponding explicit
input is `EXPECTED_CLUSTER_UID`. Fixed refusal messages remain visible; only the
separate Groq-secret deployment task suppresses output.
Experiment mode uses `mongodb://mongo:27017/howl2go-staging` for both backend and
menu seeding, with an explicit backend environment entry for runtime guards. It
marks namespace ownership. The default mode still uses the namespace-local
`howl2go` database. No production database setting changes.

The first experiment deployment refuses an existing backend, backend Secret or
seed Job; it cannot convert shared staging. Use a fresh dedicated reservation if
any is present. Do not delete shared resources or patch their database URI to
satisfy this precondition. Repeating experiment mode preserves credentials,
dataset and the completed seed Job; it never clears user/cart records. A standard
redeploy refuses an experiment-owned namespace, so it cannot silently switch the
dataset. A mismatched cluster UID, namespace owner, database URI or production
workload fails before deployment mutations.

Provision dedicated normal users through the staging registration API after menu
seeding, with passwords in ignored private files. Record account count and a
non-secret dataset revision in workload metadata. Do not run destructive Jest
suites against this deployment. End the reservation when experiments finish;
do not treat its local-path storage as a backup. Recreate accounts and a fresh
baseline on a replacement VM instead of pooling different VM results.
