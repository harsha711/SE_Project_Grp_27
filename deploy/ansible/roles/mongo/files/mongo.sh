#!/usr/bin/env bash
set -euo pipefail
bind_ip="${1:?Pass the private IP MongoDB listens on}"
image="${2:?Pass the MongoDB image}"
env_file="${3:?Pass the credentials file}"
[[ "$bind_ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || { echo "Invalid bind IP: $bind_ip" >&2; exit 2; }
test -s "$env_file"
name=howl2go-mongo
# Host networking sends clients through the INPUT chain, where the scoped rule and VCL's final reject apply.
# A published Docker port is DNATed and then accepted in Docker's FORWARD chain from any VCL address.
want="true $image host [\"--bind_ip\",\"127.0.0.1,$bind_ip\"]"
data=' volume:howl2go-mongo'
# Listed, not inferred from a failed inspect: a Docker error must stop the script, not read as no container and
# skip the mount check below on the way to rm -f. Assigned first, since set -e ignores a failure inside a condition.
containers="$(docker container ls -a --format '{{.Names}}')"
have=''
if grep -qxF "$name" <<<"$containers"; then
  have="$(docker inspect -f '{{.State.Running}} {{.Config.Image}} {{.HostConfig.NetworkMode}} {{json .Args}}{{range .Mounts}}{{if eq .Destination "/data/db"}} {{.Type}}:{{.Name}}{{end}}{{end}}' "$name")"
fi
[[ "$have" == "$want$data" ]] && exit 0
# The replacement mounts the named volume, so a container keeping its data anywhere else would come back empty.
[[ -z "$have" || "$have" == *"$data" ]] || {
  echo "$name keeps /data/db outside the howl2go-mongo volume (${have##* }); copy the data into that volume first" >&2
  exit 1
}

# Pull before removing, so a failed pull leaves the running database in place.
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image" >/dev/null
# The data lives in the named volume, so replacing the container keeps it.
docker rm -f "$name" >/dev/null 2>&1 || true
docker run -d --name "$name" --restart unless-stopped --network host \
  --env-file "$env_file" -v howl2go-mongo:/data/db "$image" --bind_ip "127.0.0.1,$bind_ip" >/dev/null
echo MONGO_STARTED
