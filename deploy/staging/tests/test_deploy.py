"""Verify deploy failure paths and secret transport without touching a cluster."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "deploy.sh"


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.calls = self.root / "calls"
        self.manifest = self.root / "secret.json"
        kubectl = self.root / "kubectl"
        kubectl.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ['CALLS'], 'a') as log:
    log.write(json.dumps(args) + '\\n')
if args[:3] == ['get', 'secret', 'backend-secrets']:
    if os.environ['SECRET_ERROR'] == 'true':
        sys.exit(42)
    if os.environ['EXISTING_SECRET'] == 'true':
        print('secret/backend-secrets')
elif args[:3] == ['get', 'job', 'seed-fastfood']:
    if '-o' in args and args[-1] == 'name':
        if os.environ['EXISTING_JOB'] == 'true':
            print('job.batch/seed-fastfood')
    elif os.environ['FAILED_JOB'] == 'true':
        print('True')
elif args[:1] == ['create'] and args[-2:] == ['-f', '-']:
    pathlib.Path(os.environ['MANIFEST']).write_text(sys.stdin.read())
elif args[:2] == ['label', '--local']:
    # Pass the YAML through with the requested labels so the test can see what reaches apply.
    sys.stdout.write(sys.stdin.read() + '# labels: ' + ' '.join(args[6:]) + '\\n')
elif args[:1] == ['apply'] and args[-2:] == ['-f', '-']:
    with open(os.environ['APPLIED'], 'a') as applied:
        applied.write(sys.stdin.read())
''')
        kubectl.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        CALLS=str(self.calls), MANIFEST=str(self.manifest),
                        APPLIED=str(self.root / "applied"),
                        EXISTING_SECRET="false", EXISTING_JOB="false",
                        FAILED_JOB="false", SECRET_ERROR="false", GROQ_API_KEY="")

    def run_deploy(self):
        return subprocess.run(["bash", str(SCRIPT)], env=self.env,
                              capture_output=True, text=True)

    def commands(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_secret_round_trip_and_no_secret_arguments(self):
        for key in ('', 'test-key-"quoted"\\backslash\nnext line'):
            with self.subTest(key=key):
                self.env['GROQ_API_KEY'] = key
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                manifest = json.loads(self.manifest.read_text())
                self.assertEqual(base64.b64decode(manifest['data']['GROQ_API_KEY']).decode(), key)
                self.assertEqual(manifest['stringData']['MONGODB_URI'], 'mongodb://mongo:27017/howl2go')
                arguments = self.calls.read_text()
                for field in ('JWT_SECRET', 'JWT_REFRESH_SECRET', 'SESSION_SECRET'):
                    value = base64.b64decode(manifest['data'][field]).decode()
                    self.assertEqual(len(value), 64)
                    int(value, 16)
                    self.assertNotIn(value, arguments)
                self.assertTrue(all('--from-literal' not in arg for cmd in self.commands() for arg in cmd))
                if key:
                    self.assertNotIn(key, arguments)

    def test_existing_secret_and_job_are_not_recreated(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true')
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.manifest.exists())
        self.assertFalse(any(cmd[0] == 'create' and 'seed/seed-job.yaml' in cmd for cmd in self.commands()))
        self.assertTrue(any(cmd[0] == 'wait' for cmd in self.commands()))

    def test_generated_objects_are_labeled_on_every_run(self):
        for existing in ('false', 'true'):
            with self.subTest(existing_secret=existing):
                self.calls.unlink(missing_ok=True)
                (self.root / 'applied').unlink(missing_ok=True)
                self.env['EXISTING_SECRET'] = existing
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                labels = [cmd for cmd in self.commands() if cmd[0] == 'label']
                self.assertIn(['label', 'secret', 'backend-secrets', '-n', 'staging', '--overwrite',
                               'app.kubernetes.io/name=howl2go', 'app.kubernetes.io/component=backend'],
                              labels)
                self.assertIn(['label', '--local', '-f', '-', '-o', 'yaml',
                               'app.kubernetes.io/name=howl2go', 'app.kubernetes.io/component=seed'],
                              labels)
                self.assertIn('# labels: app.kubernetes.io/name=howl2go app.kubernetes.io/component=seed',
                              (self.root / 'applied').read_text())

    def test_failed_job_exits_before_waiting_and_preserves_diagnostics(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true', FAILED_JOB='true')
        result = self.run_deploy()
        self.assertEqual(result.returncode, 1)
        self.assertIn('kubectl delete job/seed-fastfood -n staging', result.stderr)
        self.assertFalse(any(cmd[0] in ('wait', 'delete') for cmd in self.commands()))

    def test_secret_lookup_error_does_not_attempt_creation(self):
        self.env['SECRET_ERROR'] = 'true'
        result = self.run_deploy()
        self.assertEqual(result.returncode, 42)
        self.assertFalse(self.manifest.exists())


if __name__ == '__main__':
    unittest.main()
