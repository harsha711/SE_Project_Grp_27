"""Shared release-check identity and internal Service validation."""
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/resilience'))
from server_sli import NoRedirect, need  # noqa: E402; shared transport also used by publication


def identity(env, check='staging-sli'):
    need(re.fullmatch(r'[a-z][a-z0-9-]{0,31}', check), 'invalid_check')
    version = env.get('GITHUB_SHA', '')
    release = env.get('GITHUB_REF_NAME', '')
    run = env.get('GITHUB_RUN_ID', '') + '.' + env.get('GITHUB_RUN_ATTEMPT', '')
    need(re.fullmatch('[a-f0-9]{40}', version), 'invalid_version')
    need(re.fullmatch(r'release/[A-Za-z0-9][A-Za-z0-9._-]{0,62}', release), 'invalid_release')
    need(re.fullmatch(r'[1-9][0-9]{0,19}\.[1-9][0-9]{0,5}', run), 'invalid_run')
    return dict(namespace='staging', check=check, version=version, release=release, run_id=run,
                execution='github-actions' if env.get('GITHUB_ACTIONS') == 'true' else 'manual-validation')


def resource(kind, name, namespace):
    result = subprocess.run(['kubectl', '--request-timeout=10s', 'get', kind, name,
                             '-n', namespace, '-o', 'json'], capture_output=True, timeout=15, check=True)
    need(len(result.stdout) <= 1048576, 'resource_too_large')
    return json.loads(result.stdout)


def service_url(service, port, namespace=None):
    spec = service['spec']
    address = ipaddress.ip_address(spec['clusterIP'])
    need((namespace is None or service['metadata']['namespace'] == namespace) and
         address.is_private and not address.is_loopback and
         spec.get('type', 'ClusterIP') == 'ClusterIP' and not spec.get('externalIPs') and
         any(p['port'] == port for p in spec['ports']), 'unsupported_service')
    return f'http://{f"[{address}]" if address.version == 6 else address}:{port}'


