#!/usr/bin/env python3
"""Render Prometheus ingress rules from verified Kubernetes node addresses."""
import ipaddress
import json
import sys


def policy(nodes):
    addresses = set()
    items = nodes.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('missing_nodes')
    for node in items:
        current = [entry['address'] for entry in node['status']['addresses'] if entry['type'] == 'InternalIP']
        if not current:
            raise ValueError('missing_node_address')
        for raw in current:
            address = ipaddress.ip_address(raw)
            if address.is_loopback or address.is_unspecified or address.is_multicast or address.is_link_local:
                raise ValueError('invalid_node_address')
            addresses.add(str(address) + ('/32' if address.version == 4 else '/128'))
        annotations = node.get('metadata', {}).get('annotations', {})
        if annotations.get('flannel.alpha.coreos.com/backend-type') == 'vxlan':
            # Cross-node host traffic is masqueraded to flannel.1, the reserved
            # subnet base. Allow that /32, never the subnet containing app pods.
            subnet = ipaddress.ip_network(node['spec']['podCIDR'], strict=True)
            if subnet.version != 4 or subnet.prefixlen != 24 or not subnet.is_private:
                raise ValueError('unsupported_flannel_subnet')
            addresses.add(str(subnet.network_address) + '/32')
    return {
        'apiVersion': 'networking.k8s.io/v1', 'kind': 'NetworkPolicy',
        'metadata': {'name': 'prometheus-trusted-ingress', 'namespace': 'monitoring'},
        'spec': {
            'podSelector': {'matchLabels': {'app.kubernetes.io/name': 'prometheus'}},
            'policyTypes': ['Ingress'],
            'ingress': [
                {'from': [{'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'monitoring'}}}],
                 # The pinned chart also scrapes the config reloader's metrics.
                 'ports': [{'protocol': 'TCP', 'port': 9090}, {'protocol': 'TCP', 'port': 8080}]},
                {'from': [{'ipBlock': {'cidr': address}} for address in sorted(addresses)],
                 'ports': [{'protocol': 'TCP', 'port': 9090}]},
            ],
        },
    }


if __name__ == '__main__':
    try:
        raw = sys.stdin.buffer.read(1048577)
        if len(raw) > 1048576:
            raise ValueError('nodes_too_large')
        print(json.dumps(policy(json.loads(raw))))
    except Exception:
        print('Cannot build Prometheus ingress policy from node identities', file=sys.stderr)
        raise SystemExit(1)
