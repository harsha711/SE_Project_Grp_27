"""Exercise the actual pod readiness command without a cluster."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

import yaml


@unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the pod readiness probe')
class ReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playbook = Path(__file__).resolve().parents[1] / 'site.yml'
        tasks = yaml.safe_load(playbook.read_text())[0]['tasks'][0]['block']
        task = next(t for t in tasks if t['name'] == 'Verify backend readiness inside the backend pod')
        cls.probe = task['ansible.builtin.command']['argv'][-1]

    def run_probe(self, status, body):
        stub = ('globalThis.fetch = async () => ({status: ' + str(status)
                + ', json: async () => JSON.parse(' + json.dumps(body) + ')});\n')
        return subprocess.run(
            ['node', '--input-type=module', '-e', stub + self.probe],
            capture_output=True, text=True, timeout=15,
        )

    def test_accepts_ready_response(self):
        result = self.run_probe(200, '{"status":"ready"}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'status': 'ready'})

    def test_rejects_unhealthy_or_malformed_responses(self):
        for status, body in [(503, '{"status":"ready"}'),
                             (200, '{"status":"not ready"}'),
                             (200, '{}'), (200, 'invalid JSON')]:
            with self.subTest(status=status, body=body):
                self.assertNotEqual(self.run_probe(status, body).returncode, 0)
