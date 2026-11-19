#!/usr/bin/env bash
# Keeps this project's nftables rules on a VCL host: the K3s rules when K3S_PEERS is set and the MongoDB rule when
# MONGO_PEERS is set. Both are the cluster nodes' private IPs, comma-separated.
# Native VCL nftables sets cannot be parsed by iptables, so its own rules are left as they are.
set -euo pipefail
[[ -n "${K3S_PEERS:-}" || -n "${MONGO_PEERS:-}" ]] || { echo "Set K3S_PEERS or MONGO_PEERS" >&2; exit 2; }

batch=''
declare -A listing

# Prints an address list the way nft does: numeric order, braces only around several.
saddr() {
  [[ "$1" =~ ^[0-9]+(\.[0-9]+){3}(,[0-9]+(\.[0-9]+){3})*$ ]] || { echo "Invalid peers: $1" >&2; exit 2; }
  local sorted
  mapfile -t sorted < <(tr , '\n' <<<"$1" | sort -u -t. -k1,1n -k2,2n -k3,3n -k4,4n)
  if (( ${#sorted[@]} == 1 )); then echo "${sorted[0]}"; else echo "{ $(printf '%s, ' "${sorted[@]}" | sed 's/, $//') }"; fi
}

# ensure <chain> <tag> <rule>, with <rule> written exactly as nft prints it, so it can be compared with the listing.
# Nothing changes only when the one rule whose comment is the tag, or the tag and a node list, is exactly <rule>.
# Otherwise every rule with the tag is replaced, so neither a leftover rule nor a hand-edited one keeps a source open.
ensure() {
  local chain="$1" tag="$2" rule="$3" handles handle
  [[ -v "listing[$chain]" ]] || listing[$chain]="$(nft -a list chain ip filter "$chain")"
  mapfile -t handles < <(sed -En "s/.*comment \"$tag( [^\"]*)?\" # handle ([0-9]+)\$/\2/p" <<<"${listing[$chain]}")
  if [[ ${#handles[@]} == 1 ]] && grep -qxF -- $'\t\t'"$rule # handle ${handles[0]}" <<<"${listing[$chain]}"; then return 0; fi
  for handle in "${handles[@]}"; do
    batch+="delete rule ip filter $chain handle $handle"$'\n'
  done
  batch+="insert rule ip filter $chain $rule"$'\n'
}

# The node list is kept in the comment as well, so the listing shows which run wrote the rule.
if [[ -n "${K3S_PEERS:-}" ]]; then
  peers="$(saddr "$K3S_PEERS")"
  # API, kubelet and node-exporter (Prometheus scrapes it on the node's address) from pods on this node
  ensure INPUT howl2go-pod-api 'iifname "cni0" ip saddr 10.42.0.0/16 tcp dport { 6443, 9100, 10250 } accept comment "howl2go-pod-api"'
  ensure FORWARD howl2go-pod-egress 'iifname "cni0" ip saddr 10.42.0.0/16 accept comment "howl2go-pod-egress"'
  ensure FORWARD howl2go-pod-ingress 'oifname "cni0" ip daddr 10.42.0.0/16 accept comment "howl2go-pod-ingress"'
  # API, kubelet, flannel VXLAN and node-exporter from cluster nodes only: a pod's scrape of another node arrives from
  # its own node's address. nft prints the ports in this order, whatever order they are written in.
  ensure INPUT howl2go-peers "ip saddr $peers meta l4proto . th dport { tcp . 10250, udp . 8472, tcp . 6443, tcp . 9100 } accept comment \"howl2go-peers $K3S_PEERS\""
fi
if [[ -n "${MONGO_PEERS:-}" ]]; then
  peers="$(saddr "$MONGO_PEERS")"
  ensure INPUT howl2go-mongo "ip saddr $peers tcp dport 27017 accept comment \"howl2go-mongo $MONGO_PEERS\""
fi

[[ -n "$batch" ]] || exit 0
printf '%s' "$batch" | nft --check -f -
printf '%s' "$batch" | nft -f -
echo FIREWALL_UPDATED
