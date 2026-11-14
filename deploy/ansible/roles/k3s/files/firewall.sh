#!/usr/bin/env bash
set -euo pipefail
peers="${K3S_PEERS:?Set K3S_PEERS to the cluster nodes private IPs, comma-separated}"
[[ "$peers" =~ ^[0-9]+(\.[0-9]+){3}(,[0-9]+(\.[0-9]+){3})*$ ]] || { echo "Invalid K3S_PEERS: $peers" >&2; exit 2; }
input_rules="$(nft -a list chain ip filter INPUT)"
forward_rules="$(nft list chain ip filter FORWARD)"
batch=''
# Native VCL nftables sets cannot be parsed by iptables; leave its rules intact.
if [[ "$input_rules" != *'comment "howl2go-pod-api"'* ]]; then
  batch+='insert rule ip filter INPUT iifname "cni0" ip saddr 10.42.0.0/16 tcp dport { 6443, 10250 } accept comment "howl2go-pod-api"'$'\n'
fi
if [[ "$forward_rules" != *'comment "howl2go-pod-egress"'* ]]; then
  batch+='insert rule ip filter FORWARD iifname "cni0" ip saddr 10.42.0.0/16 accept comment "howl2go-pod-egress"'$'\n'
fi
if [[ "$forward_rules" != *'comment "howl2go-pod-ingress"'* ]]; then
  batch+='insert rule ip filter FORWARD oifname "cni0" ip daddr 10.42.0.0/16 accept comment "howl2go-pod-ingress"'$'\n'
fi
# API, kubelet and flannel VXLAN from cluster nodes only. The node list lives in the comment
# so a changed list replaces the old rule instead of leaving stale peers open.
peer_comment="howl2go-peers $peers"
if [[ "$input_rules" != *"comment \"$peer_comment\""* ]]; then
  while read -r handle; do
    batch+="delete rule ip filter INPUT handle $handle"$'\n'
  done < <(sed -n 's/.*comment "howl2go-peers [^"]*" # handle \([0-9]*\)$/\1/p' <<<"$input_rules")
  batch+="insert rule ip filter INPUT ip saddr { $peers } meta l4proto . th dport { tcp . 6443, tcp . 10250, udp . 8472 } accept comment \"$peer_comment\""$'\n'
fi
if [[ -n "$batch" ]]; then
  printf '%s' "$batch" | nft --check -f -
  printf '%s' "$batch" | nft -f -
  echo FIREWALL_UPDATED
fi
