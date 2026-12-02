"""Versioned Core dependency installed by the host package, never by the user chat."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def lock(root=ROOT):
    value = json.loads((Path(root)/'deploy/assistant-image.lock.json').read_text())
    if (value.get('protocol') != '1.0' or value.get('sdk') != '0.4.0'
        or not re.fullmatch(r'ghcr\.io/wkarts/argws-assistant-core@sha256:[a-f0-9]{64}', value.get('image', ''))
        or not re.fullmatch(r'[a-f0-9]{40}', value.get('revision', ''))
        or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?', value.get('version', ''))):
        raise ValueError('Pacote do Assistant Core inválido: versão, protocolo e digest são obrigatórios.')
    return value


def service(root=ROOT):
    return {'image': lock(root)['image'], 'pull_policy': 'missing', 'init': True,
        'user': '10001:10001', 'read_only': True, 'environment': {'CORE_MODE': 'gateway'},
        'volumes': [{'type': 'volume', 'source': 'assistant_state', 'target': '/state'},
                    {'type': 'volume', 'source': 'assistant_transport', 'target': '/run/assistant'}],
        'tmpfs': ['/tmp:rw,nosuid,nodev,noexec,mode=1777'], 'cap_drop': ['ALL'],
        'security_opt': ['no-new-privileges:true'], 'networks': ['assistant', 'assistant_inference'],
        'restart': 'unless-stopped', 'healthcheck': {'test': ['CMD', 'python', '-c',
            "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health/live',timeout=3))['protocol']=='1.0'"],
            'interval': '10s', 'timeout': '4s', 'retries': 5},
        'logging': {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}}}


def integrate(compose, root=ROOT):
    compose['services']['assistant-core'] = service(root)
    app = compose['services']['app']
    mounts = app.setdefault('volumes', [])
    mounts[:] = [m for m in mounts if not (isinstance(m, dict) and m.get('target') == '/run/assistant')]
    mounts.append({'type': 'volume', 'source': 'assistant_transport', 'target': '/run/assistant', 'read_only': True})
    app['networks'] = list(dict.fromkeys([*app.get('networks', ['default']), 'assistant']))
    compose.setdefault('networks', {}).update(assistant={'internal': True}, assistant_inference={})
    compose.setdefault('volumes', {}).update(assistant_state={}, assistant_transport={})
    return compose
