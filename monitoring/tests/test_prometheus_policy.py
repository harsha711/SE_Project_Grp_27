import importlib.util
import ipaddress
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'prometheus-policy.py'
spec = importlib.util.spec_from_file_location('prometheus_policy', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def nodes(*addresses):
    return {'items': [{'status': {'addresses': [{'type': 'InternalIP', 'address': value}]}}
                      for value in addresses]}


class PolicyTests(unittest.TestCase):
    def test_only_monitoring_and_exact_node_ips_can_reach_prometheus(self):
        result = module.policy(nodes('10.40.0.10', 'fd00::10', '10.40.0.10'))
        self.assertEqual(result['metadata']['namespace'], 'monitoring')
        self.assertEqual(result['spec']['podSelector']['matchLabels'], {'app.kubernetes.io/name': 'prometheus'})
        monitoring, node_rule = result['spec']['ingress']
        self.assertEqual(monitoring, {
            'from': [{'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'monitoring'}}}],
            'ports': [{'protocol': 'TCP', 'port': 9090}, {'protocol': 'TCP', 'port': 8080}],
        })
        self.assertEqual(node_rule['ports'], [{'protocol': 'TCP', 'port': 9090}])
        self.assertEqual(node_rule['from'], [
            {'ipBlock': {'cidr': '10.40.0.10/32'}}, {'ipBlock': {'cidr': 'fd00::10/128'}},
        ])
        self.assertEqual(result['spec']['policyTypes'], ['Ingress'])
        self.assertNotIn('egress', result['spec'])

    def test_flannel_host_routes_allow_reserved_bases_but_no_application_pod_range(self):
        data = nodes('10.40.0.10', '10.40.0.11')
        for index, node in enumerate(data['items']):
            node['metadata'] = {'annotations': {'flannel.alpha.coreos.com/backend-type': 'vxlan'}}
            node['spec'] = {'podCIDR': f'10.42.{index}.0/24'}
        result = module.policy(data)
        cidrs = {row['ipBlock']['cidr'] for row in result['spec']['ingress'][1]['from']}
        self.assertEqual(cidrs, {'10.40.0.10/32', '10.40.0.11/32', '10.42.0.0/32', '10.42.1.0/32'})
        for pod in ['10.42.0.2', '10.42.0.254', '10.42.1.2', '10.42.1.254']:
            self.assertFalse(any(ipaddress.ip_address(pod) in ipaddress.ip_network(cidr) for cidr in cidrs))
        data['items'].pop(0)
        remaining = module.policy(data)['spec']['ingress'][1]['from']
        self.assertEqual({row['ipBlock']['cidr'] for row in remaining}, {'10.40.0.11/32', '10.42.1.0/32'})

    def test_invalid_flannel_subnets_refuse_to_render_a_policy(self):
        for subnet in [None, '', '10.42.0.2/24', '10.42.0.0/16', '8.8.8.0/24', 'fd00::/64']:
            data = nodes('10.40.0.10')
            data['items'][0].update(metadata={'annotations': {'flannel.alpha.coreos.com/backend-type': 'vxlan'}},
                                    spec={'podCIDR': subnet})
            with self.subTest(subnet=subnet), self.assertRaises(ValueError):
                module.policy(data)

    def test_malformed_or_missing_node_addresses_never_generate_a_policy(self):
        for value in [{}, {'items': []}, {'items': [{'status': {'addresses': []}}]},
                      nodes('0.0.0.0'), nodes('127.0.0.1'), nodes('169.254.0.1'),
                      nodes('224.0.0.1'), nodes('10.40.0.0/16')]:
            with self.subTest(value=value), self.assertRaises((ValueError, KeyError)):
                module.policy(value)

    def test_reconciliation_removes_departed_node_addresses(self):
        before = module.policy(nodes('10.40.0.10', '10.40.0.11'))
        after = module.policy(nodes('10.40.0.11'))
        self.assertNotEqual(before, after)
        self.assertEqual(after['spec']['ingress'][1]['from'], [{'ipBlock': {'cidr': '10.40.0.11/32'}}])


if __name__ == '__main__':
    unittest.main()
