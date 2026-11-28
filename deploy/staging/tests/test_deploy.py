"""Verify deploy failure paths and secret transport without touching a cluster."""
import base64
import json
import os
import re
from pathlib import Path
import shutil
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
import base64, json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ['CALLS'], 'a') as log:
    log.write(json.dumps(args) + '\\n')
if args[:2] == ['get', 'namespace']:
    if os.environ.get('NAMESPACE_ERROR') == 'true': sys.exit(43)
    print(os.environ.get('CLUSTER_UID', '') if args[2] == 'kube-system' else os.environ.get('EXPERIMENT_OWNER', ''))
elif args[:2] == ['get', 'pods']:
    print(os.environ.get('PRODUCTION_PODS', ''))
elif args[:3] == ['get', 'deployment', 'backend']:
    if os.environ.get('EXISTING_BACKEND') == 'true': print('deployment.apps/backend')
elif args[:3] == ['get', 'secret', 'backend-secrets']:
    if os.environ['SECRET_ERROR'] == 'true':
        sys.exit(42)
    if os.environ['EXISTING_SECRET'] == 'true':
        stored = json.loads(pathlib.Path(os.environ['STORED']).read_text())
        if args[-1] == 'name': print('secret/backend-secrets')
        elif 'GROQ_API_KEY' in args[-1]: print(stored['key'], end='')
        elif 'resourceVersion' in args[-1]: print(stored['version'], end='')
        else: print(base64.b64encode(os.environ.get('EXPERIMENT_URI', 'mongodb://mongo:27017/howl2go-staging').encode()).decode())
elif args[:3] == ['patch', 'secret', 'backend-secrets']:
    if os.environ.get('FAIL_PATCH') == 'true': sys.exit(45)
    path = pathlib.Path(os.environ['STORED'])
    stored = json.loads(path.read_text())
    patch = json.load(sys.stdin)
    stored.update(key=patch['data']['GROQ_API_KEY'], version=stored['version'] + 1, patches=stored['patches'] + [patch])
    path.write_text(json.dumps(stored))
    print('secret/backend-secrets patched')
elif args[:2] == ['create', 'configmap'] and os.environ.get('FAIL_CONFIGMAP') == 'true':
    sys.exit(44)
elif args[:3] == ['get', 'job', 'seed-fastfood']:
    if '-o' in args and args[-1] == 'name':
        if os.environ['EXISTING_JOB'] == 'true':
            print('job.batch/seed-fastfood')
    elif os.environ['FAILED_JOB'] == 'true':
        print('True')
elif args[:1] == ['create'] and args[-2:] == ['-f', '-']:
    body = sys.stdin.read()
    if '"kind": "Secret"' in body:
        pathlib.Path(os.environ['MANIFEST']).write_text(body)
    else:
        with open(os.environ['CREATED'], 'a') as out:
            out.write(body)
elif args[:2] == ['label', '--local']:
    # Pass the YAML through with the requested labels so the test can see what reaches apply.
    sys.stdout.write(sys.stdin.read() + '# labels: ' + ' '.join(args[6:]) + '\\n')
elif args[:1] == ['apply'] and args[-2:] == ['-f', '-']:
    with open(os.environ['APPLIED'], 'a') as out:
        out.write(sys.stdin.read())
''')
        kubectl.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        CALLS=str(self.calls), MANIFEST=str(self.manifest),
                        APPLIED=str(self.root / "applied"), CREATED=str(self.root / "created"),
                        EXISTING_SECRET="false", EXISTING_JOB="false", IMAGE_TAG="0f3c9a1",
                        FAILED_JOB="false", SECRET_ERROR="false", GROQ_API_KEY="",
                        STAGING_DEPLOYMENT_MODE="standard", EXPERIMENT_OWNER="", PRODUCTION_PODS="",
                        STORED=str(self.root / "stored"))
        self.store("")

    def store(self, key, version=7):
        (self.root / "stored").write_text(json.dumps(
            {"key": base64.b64encode(key.encode()).decode(), "version": version, "patches": []}))

    def stored(self):
        return json.loads((self.root / "stored").read_text())

    def applied_secret_version(self):
        """The version in the last applied backend, which restarts its pods when it changes."""
        return re.findall(r'howl2go/backend-secrets-version: (\S+)', (self.root / 'applied').read_text())[-1]

    def run_deploy(self, script=SCRIPT):
        return subprocess.run(["bash", str(script)], env=self.env,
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

    def test_an_empty_or_different_stored_key_is_replaced_once_and_restarts_the_backend(self):
        for old in ('', 'old-dummy-key'):
            for key in ('new-dummy-key', 'dummy-"quoted"\\back $HOME `id` %s & {{ x }} \'end'):
                with self.subTest(old=old, key=key):
                    self.calls.unlink(missing_ok=True)
                    self.store(old)
                    self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true', GROQ_API_KEY=key)
                    result = self.run_deploy()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    # Nothing but the key is in the patch, so the JWT and session secrets keep their values
                    encoded = base64.b64encode(key.encode()).decode()
                    self.assertEqual(self.stored()['patches'], [{'data': {'GROQ_API_KEY': encoded}}])
                    self.assertEqual(self.applied_secret_version(), '"8"')
                    for value in (key, encoded):
                        self.assertNotIn(value, self.calls.read_text() + result.stdout + result.stderr)
                        self.assertFalse(any(value in arg for cmd in self.commands() for arg in cmd))
                    # What site.yml reports as a change
                    self.assertRegex(result.stdout, r'(?m) patched$')

                    result = self.run_deploy()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(self.stored()['patches']), 1)
                    self.assertEqual(self.applied_secret_version(), '"8"')
                    self.assertNotIn('patched', result.stdout)

    def test_no_key_leaves_the_stored_key(self):
        self.store('old-dummy-key')
        for key in ('', None):
            with self.subTest(key=key):
                self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true')
                self.env.pop('GROQ_API_KEY', None)
                if key is not None:
                    self.env['GROQ_API_KEY'] = key
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.stored()['patches'], [])
                self.assertEqual(self.applied_secret_version(), '"7"')

    def test_a_run_that_stops_after_the_patch_is_finished_by_the_next_one(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true', GROQ_API_KEY='new-dummy-key',
                        FAIL_CONFIGMAP='true')
        self.assertEqual(self.run_deploy().returncode, 44)
        self.assertEqual(self.stored()['version'], 8)
        self.assertFalse((self.root / 'applied').exists() and 'kind: Deployment' in (self.root / 'applied').read_text())

        self.env['FAIL_CONFIGMAP'] = 'false'
        for key in ('', 'new-dummy-key'):
            with self.subTest(key=key):
                self.env['GROQ_API_KEY'] = key
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(self.stored()['patches']), 1)
                self.assertEqual(self.applied_secret_version(), '"8"')

    def test_a_failed_patch_stops_before_the_deploy(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true', GROQ_API_KEY='new-dummy-key', FAIL_PATCH='true')
        self.assertEqual(self.run_deploy().returncode, 45)
        self.assertFalse((self.root / 'applied').exists())

    def test_the_version_is_on_the_backend_pod_template_only(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true')
        self.assertEqual(self.run_deploy().returncode, 0)
        documents = (self.root / 'applied').read_text().split('\n---\n')
        marked = [d for d in documents if 'backend-secrets-version' in d]
        self.assertEqual(len(marked), 1)
        self.assertIn('component: backend', marked[0])
        self.assertRegex(marked[0], r'(?s)  template:\n    metadata:.*\n      annotations:\n[^\n]*\n        howl2go/backend-secrets-version: "7"\n    spec:')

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

    def images_and_versions(self, name):
        text = (self.root / name).read_text()
        return re.findall(r'image: (howl2go-\S+)', text), re.findall(r'(?<=\s)version: (\S+)', text)

    def test_image_tag_reaches_the_app_and_seed(self):
        for tag, version in (('1234567', '"1234567"'), ('0f3c9a1', '"0f3c9a1"')):
            with self.subTest(tag=tag):
                for name in ('applied', 'created', 'calls'):
                    (self.root / name).unlink(missing_ok=True)
                self.env['IMAGE_TAG'] = tag
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('SET-BY-DEPLOY', (self.root / 'applied').read_text())
                images, versions = self.images_and_versions('applied')
                expected = tag
                self.assertEqual(images, [f'howl2go-backend:{expected}', f'howl2go-frontend:{expected}'])
                self.assertEqual(versions, [version, version])
                self.assertIn('image: mongo:4.4.30\n', (self.root / 'applied').read_text())
                self.assertEqual(self.images_and_versions('created')[0], [f'howl2go-backend:{expected}'])

    def test_invalid_image_tag_changes_nothing(self):
        for tag in (None, '', 'dev', 'latest', 'SET-BY-DEPLOY', 'a/b', 'v1;rm', '-dev', 'x' * 64, 'dev\nimage: evil'):
            with self.subTest(tag=tag):
                self.env.pop('IMAGE_TAG', None)
                if tag is not None:
                    self.env['IMAGE_TAG'] = tag
                result = self.run_deploy()
                self.assertEqual(result.returncode, 2)
                self.assertFalse(self.calls.exists())

    def test_image_line_the_pattern_misses_changes_nothing(self):
        self.env['IMAGE_TAG'] = '0f3c9a1'
        lines = {'CRLF': 'image: howl2go-backend:SET-BY-DEPLOY\r', 'quoted': 'image: "howl2go-backend:SET-BY-DEPLOY"',
                 'registry': 'image: ghcr.io/org/howl2go-backend:SET-BY-DEPLOY'}
        for manifest in ('backend.yaml', 'seed/seed-job.yaml'):
            for case, line in lines.items():
                with self.subTest(manifest=manifest, case=case):
                    copy = self.root / 'staging'
                    shutil.rmtree(copy, ignore_errors=True)
                    shutil.copytree(SCRIPT.parent, copy, ignore=shutil.ignore_patterns('tests'))
                    path = copy / manifest
                    path.write_text(path.read_text().replace('image: howl2go-backend:SET-BY-DEPLOY', line))
                    self.calls.unlink(missing_ok=True)
                    result = self.run_deploy(copy / 'deploy.sh')
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("wasn't rewritten to :0f3c9a1", result.stderr)
                    self.assertFalse(self.calls.exists())

    def test_image_registry_reaches_the_app_and_seed(self):
        for registry in ('ghcr.io/owner', 'localhost:5000/team/apps'):
            with self.subTest(registry=registry):
                for name in ('applied', 'created', 'calls'):
                    (self.root / name).unlink(missing_ok=True)
                self.env['IMAGE_REGISTRY'] = registry
                result = self.run_deploy()
                self.assertEqual(result.returncode, 0, result.stderr)
                applied = (self.root / 'applied').read_text()
                self.assertEqual(re.findall(r'image: (\S*howl2go-\S+)', applied),
                                 [f'{registry}/howl2go-backend:0f3c9a1', f'{registry}/howl2go-frontend:0f3c9a1'])
                self.assertIn('image: mongo:4.4.30\n', applied)
                self.assertEqual(re.findall(r'image: (\S*howl2go-\S+)', (self.root / 'created').read_text()),
                                 [f'{registry}/howl2go-backend:0f3c9a1'])

    def test_empty_image_registry_keeps_the_images_on_the_nodes(self):
        self.env['IMAGE_REGISTRY'] = ''
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.images_and_versions('applied')[0], ['howl2go-backend:0f3c9a1', 'howl2go-frontend:0f3c9a1'])
        self.assertEqual(self.images_and_versions('created')[0], ['howl2go-backend:0f3c9a1'])

    def test_invalid_image_registry_changes_nothing(self):
        for registry in ('GHCR.io/owner', 'ghcr.io/Owner', 'ghcr.io/owner/', '/owner', 'ghcr.io//owner',
                         'https://ghcr.io/owner', 'ghcr.io/o|x', 'ghcr.io/o&x', 'ghcr.io/o\\1', 'ghcr.io/owner;rm',
                         'ghcr.io/owner x', 'ghcr.io/owner\nimage: evil', '-ghcr.io'):
            with self.subTest(registry=registry):
                self.env['IMAGE_REGISTRY'] = registry
                result = self.run_deploy()
                self.assertEqual(result.returncode, 2)
                self.assertIn('IMAGE_REGISTRY must be lowercase', result.stderr)
                self.assertFalse(self.calls.exists())

    def test_every_app_pod_can_use_the_pull_secret(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'applied').read_text().count('- name: ghcr-pull\n'), 2)
        self.assertIn('- name: ghcr-pull\n', (self.root / 'created').read_text())

    def test_failed_job_hint_keeps_the_registry(self):
        self.env.update(EXISTING_SECRET='true', EXISTING_JOB='true', FAILED_JOB='true', IMAGE_REGISTRY='ghcr.io/owner')
        result = self.run_deploy()
        self.assertEqual(result.returncode, 1)
        self.assertIn('IMAGE_REGISTRY=ghcr.io/owner IMAGE_TAG=0f3c9a1 deploy/staging/deploy.sh', result.stderr)

    def test_secret_lookup_error_does_not_attempt_creation(self):
        self.env['SECRET_ERROR'] = 'true'
        result = self.run_deploy()
        self.assertEqual(result.returncode, 42)
        self.assertFalse(self.manifest.exists())


    def experiment_mode(self):
        self.env.update(STAGING_DEPLOYMENT_MODE='experiment', DEDICATED_EXPERIMENT_VM='true',
                        EXPECTED_CLUSTER_UID='12345678-1234-1234-1234-123456789abc',
                        CLUSTER_UID='12345678-1234-1234-1234-123456789abc')

    def assert_no_mutations(self):
        self.assertFalse(any(c[0] in ('apply', 'create', 'annotate', 'label', 'delete') for c in self.commands()))

    def test_experiment_mode_refuses_invalid_settings_without_cluster_calls(self):
        for updates in ({'STAGING_DEPLOYMENT_MODE': 'unknown'},
                        {'STAGING_DEPLOYMENT_MODE': 'experiment'},
                        {'STAGING_DEPLOYMENT_MODE': 'experiment', 'DEDICATED_EXPERIMENT_VM': 'true',
                         'EXPECTED_CLUSTER_UID': 'bad;value'}):
            with self.subTest(updates=updates):
                self.calls.unlink(missing_ok=True)
                self.env.update(updates)
                result = self.run_deploy()
                self.assertEqual(result.returncode, 2)
                self.assertFalse(self.calls.exists())

    def test_standalone_preflight_refuses_shared_or_production_targets_without_writes(self):
        self.experiment_mode()
        for updates in [{'EXISTING_BACKEND':'true'},{'PRODUCTION_PODS':'production-uid'},
                        {'EXPERIMENT_OWNER':'12345678-1234-1234-1234-123456789abc',
                         'EXISTING_SECRET':'true','EXPERIMENT_URI':'mongodb://mongo:27017/howl2go'}]:
            with self.subTest(updates=updates):
                env={**self.env,**updates}
                self.calls.unlink(missing_ok=True)
                result=subprocess.run(['bash',str(SCRIPT.with_name('experiment-preflight.sh'))],env=env,capture_output=True,text=True)
                self.assertEqual(result.returncode,2)
                self.assert_no_mutations()

    def test_standalone_preflight_accepts_owned_isolated_targets_without_writes(self):
        self.experiment_mode()
        self.env.update(EXPERIMENT_OWNER=self.env['CLUSTER_UID'],EXISTING_SECRET='true')
        result=subprocess.run(['bash',str(SCRIPT.with_name('experiment-preflight.sh'))],env=self.env,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,'')
        self.assert_no_mutations()

    def test_standalone_preflight_preserves_an_operator_supplied_cluster_identity(self):
        self.experiment_mode()
        self.env['EXPECTED_CLUSTER_UID'] = '87654321-4321-4321-4321-cba987654321'
        result = subprocess.run(['bash', str(SCRIPT.with_name('experiment-preflight.sh'))],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Cluster identity mismatch', result.stderr)
        self.assert_no_mutations()

    def test_standalone_preflight_can_discover_identity_when_not_supplied(self):
        self.experiment_mode()
        self.env.pop('EXPECTED_CLUSTER_UID')
        result = subprocess.run(['bash', str(SCRIPT.with_name('experiment-preflight.sh'))],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_no_mutations()

    def test_standard_mode_refuses_an_experiment_namespace_before_mutation(self):
        self.env['EXPERIMENT_OWNER'] = '12345678-1234-1234-1234-123456789abc'
        self.assertEqual(self.run_deploy().returncode, 2)
        self.assert_no_mutations()

    def test_experiment_mode_refuses_wrong_cluster_existing_staging_or_production(self):
        cases = [{'CLUSTER_UID': 'another-cluster'}, {'EXISTING_SECRET': 'true'},
                 {'EXISTING_BACKEND': 'true'}, {'EXISTING_JOB': 'true'}, {'PRODUCTION_PODS': 'production-uid'},
                 {'EXPERIMENT_OWNER': 'another-owner'}]
        initial = dict(self.env)
        for updates in cases:
            with self.subTest(updates=updates):
                self.env = dict(initial); self.experiment_mode(); self.env.update(updates)
                self.calls.unlink(missing_ok=True)
                result = self.run_deploy()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assert_no_mutations()

    def test_namespace_api_failure_is_not_treated_as_missing_ownership(self):
        self.env['NAMESPACE_ERROR'] = 'true'
        self.assertEqual(self.run_deploy().returncode, 43)
        self.assert_no_mutations()

    def test_fresh_experiment_mode_pins_database_for_backend_and_seed(self):
        self.experiment_mode()
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest['stringData']['MONGODB_URI'], 'mongodb://mongo:27017/howl2go-staging')
        applied = (self.root / 'applied').read_text()
        self.assertIn('name: MONGODB_URI\n              value: mongodb://mongo:27017/howl2go-staging', applied)
        self.assertIn('name: backend-secrets', (self.root / 'created').read_text())
        self.assertIn('name: MONGODB_URI\n              value: mongodb://mongo:27017/howl2go-staging', (self.root / 'created').read_text())
        self.assertTrue(any(c[:3] == ['annotate', 'namespace', 'staging'] for c in self.commands()))

    def test_repeated_experiment_deploy_preserves_credentials_and_seed(self):
        self.experiment_mode()
        self.env.update(EXPERIMENT_OWNER=self.env['EXPECTED_CLUSTER_UID'], EXISTING_SECRET='true', EXISTING_JOB='true')
        for _ in range(2):
            self.assertEqual(self.run_deploy().returncode, 0)
        self.assertFalse(self.manifest.exists())
        self.assertFalse((self.root / 'created').exists())
        self.assertFalse(any(c[0] == 'delete' for c in self.commands()))

    def test_a_repeated_experiment_deploy_never_changes_the_stored_key(self):
        self.experiment_mode()
        self.env.update(EXPERIMENT_OWNER=self.env['EXPECTED_CLUSTER_UID'], EXISTING_SECRET='true', EXISTING_JOB='true',
                        GROQ_API_KEY='new-dummy-key')
        for old in ('', 'old-dummy-key'):
            with self.subTest(old=old):
                self.store(old)
                self.assertEqual(self.run_deploy().returncode, 0)
                self.assertEqual(self.stored()['patches'], [])
                self.assertEqual(self.applied_secret_version(), '"7"')

    def test_experiment_mode_refuses_changed_database_without_printing_uri(self):
        self.experiment_mode()
        self.env.update(EXPERIMENT_OWNER=self.env['EXPECTED_CLUSTER_UID'], EXISTING_SECRET='true',
                        EXPERIMENT_URI='mongodb://private-user:private-password@other/howl2go')
        result = self.run_deploy()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('private-password', result.stdout + result.stderr + self.calls.read_text())
        self.assert_no_mutations()


class K3dUpTests(unittest.TestCase):
    def test_a_moving_or_malformed_tag_is_refused_before_any_cluster_or_build(self):
        with tempfile.TemporaryDirectory() as temp:
            calls = Path(temp) / 'calls'
            for tool in ('k3d', 'docker', 'kubectl'):
                (Path(temp) / tool).write_text(f'#!/bin/bash\necho "{tool} $*" >> "{calls}"\n')
                (Path(temp) / tool).chmod(0o700)
            env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}")
            for tag in ('dev', 'latest', 'SET-BY-DEPLOY', 'a/b', '-x'):
                with self.subTest(tag=tag):
                    result = subprocess.run(['bash', str(SCRIPT.parents[1] / 'local/k3d-up.sh')],
                                            env=dict(env, IMAGE_TAG=tag), capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertFalse(calls.exists())

    def test_a_registry_left_in_the_shell_is_not_used(self):
        with tempfile.TemporaryDirectory() as temp:
            applied = Path(temp) / 'applied'
            for tool in ('k3d', 'docker'):
                (Path(temp) / tool).write_text('#!/bin/bash\n')
                (Path(temp) / tool).chmod(0o700)
            (Path(temp) / 'kubectl').write_text(
                f'#!/bin/bash\nif [ "$1" = apply ] && [ "${{@: -1}}" = - ]; then cat >> "{applied}"; fi\n')
            (Path(temp) / 'kubectl').chmod(0o700)
            env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}",
                       IMAGE_TAG='0f3c9a1', IMAGE_REGISTRY='ghcr.io/owner')
            result = subprocess.run(['bash', str(SCRIPT.parents[1] / 'local/k3d-up.sh')],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(re.findall(r'image: (\S*howl2go-\S+)', applied.read_text()),
                             ['howl2go-backend:0f3c9a1', 'howl2go-frontend:0f3c9a1'])


if __name__ == '__main__':
    unittest.main()
