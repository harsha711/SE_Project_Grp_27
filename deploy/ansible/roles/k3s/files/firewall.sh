#!/usr/bin/env bash
set -euo pipefail
input_rules="$(nft list chain ip filter INPUT)"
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
if [[ -n "$batch" ]]; then
  printf '%s' "$batch" | nft --check -f -
  printf '%s' "$batch" | nft -f -
  echo FIREWALL_UPDATED
fi
