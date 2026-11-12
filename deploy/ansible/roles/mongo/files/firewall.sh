#!/usr/bin/env bash
set -euo pipefail
peers="${MONGO_PEERS:?Set MONGO_PEERS to the cluster nodes private IPs, comma-separated}"
[[ "$peers" =~ ^[0-9]+(\.[0-9]+){3}(,[0-9]+(\.[0-9]+){3})*$ ]] || { echo "Invalid MONGO_PEERS: $peers" >&2; exit 2; }
rules="$(nft -a list chain ip filter INPUT)"
# The node list lives in the comment so a changed list replaces the old rule instead of leaving stale peers open.
comment="howl2go-mongo $peers"
[[ "$rules" == *"comment \"$comment\""* ]] && exit 0
batch=''
while read -r handle; do
  batch+="delete rule ip filter INPUT handle $handle"$'\n'
done < <(sed -n 's/.*comment "howl2go-mongo[^"]*" # handle \([0-9]*\)$/\1/p' <<<"$rules")
batch+="insert rule ip filter INPUT ip saddr { $peers } tcp dport 27017 accept comment \"$comment\""$'\n'
printf '%s' "$batch" | nft --check -f -
printf '%s' "$batch" | nft -f -
echo FIREWALL_UPDATED
