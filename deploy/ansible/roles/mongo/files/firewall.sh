#!/usr/bin/env bash
set -euo pipefail
peers="${MONGO_PEERS:?Set MONGO_PEERS to the cluster nodes private IPs, comma-separated}"
[[ "$peers" =~ ^[0-9]+(\.[0-9]+){3}(,[0-9]+(\.[0-9]+){3})*$ ]] || { echo "Invalid MONGO_PEERS: $peers" >&2; exit 2; }
rules="$(nft -a list chain ip filter INPUT)"
# The node list lives in the comment so a changed list replaces the old rule instead of leaving stale peers open.
comment="howl2go-mongo $peers"
mapfile -t handles < <(sed -En 's/.*comment "howl2go-mongo( [^"]*)?" # handle ([0-9]+)$/\2/p' <<<"$rules")
# The rule as nft prints it: peers in numeric order, braces only around several. Unchanged only when the sole
# tagged rule is exactly this, so a leftover tagged rule or a hand-edited one can't keep other sources open.
mapfile -t sorted < <(tr , '\n' <<<"$peers" | sort -u -t. -k1,1n -k2,2n -k3,3n -k4,4n)
saddr="${sorted[0]}"
(( ${#sorted[@]} == 1 )) || saddr="{ $(printf '%s, ' "${sorted[@]}" | sed 's/, $//') }"
expected=$'\t\t'"ip saddr $saddr tcp dport 27017 accept comment \"$comment\" # handle ${handles[0]:-}"
[[ ${#handles[@]} == 1 ]] && grep -qxF -- "$expected" <<<"$rules" && exit 0
batch=''
for handle in "${handles[@]}"; do
  batch+="delete rule ip filter INPUT handle $handle"$'\n'
done
batch+="insert rule ip filter INPUT ip saddr { $peers } tcp dport 27017 accept comment \"$comment\""$'\n'
printf '%s' "$batch" | nft --check -f -
printf '%s' "$batch" | nft -f -
echo FIREWALL_UPDATED
