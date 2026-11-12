"""Exercise the actual pod readiness command without a cluster."""
import json
import os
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
        task = next(t for t in tasks if t['name'] == 'Verify backend readiness from the frontend pod')
        cls.probe = task['ansible.builtin.command']['argv'][-1]

    def run_probe(self, status, body, backend_url='http://backend:4000'):
        # The stub only answers the Service URL, so a probe that bypasses BACKEND_URL fails.
        stub = ('globalThis.fetch = async (url) => {\n'
                "  if (url !== 'http://backend:4000/api/health/ready') throw new Error(url);\n"
                '  return {status: ' + str(status)
                + ', json: async () => JSON.parse(' + json.dumps(body) + ')};\n};\n')
        env = {k: v for k, v in os.environ.items() if k != 'BACKEND_URL'}
        if backend_url is not None:
            env['BACKEND_URL'] = backend_url
        return subprocess.run(
            ['node', '--input-type=module', '-e', stub + self.probe],
            capture_output=True, text=True, timeout=15, env=env,
        )

    def test_accepts_ready_response(self):
        result = self.run_probe(200, '{"status":"ready"}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'status': 'ready'})

    def test_rejects_missing_or_wrong_backend_url(self):
        for backend_url in [None, '', 'http://backend:3000']:
            with self.subTest(backend_url=backend_url):
                self.assertNotEqual(self.run_probe(200, '{"status":"ready"}', backend_url).returncode, 0)

    def test_rejects_unhealthy_or_malformed_responses(self):
        for status, body in [(503, '{"status":"ready"}'),
                             (200, '{"status":"not ready"}'),
                             (200, '{}'), (200, 'invalid JSON')]:
            with self.subTest(status=status, body=body):
                self.assertNotEqual(self.run_probe(status, body).returncode, 0)
