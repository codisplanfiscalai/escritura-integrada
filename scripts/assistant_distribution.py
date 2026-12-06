"""Versioned Core dependency installed by the host package, never by the user chat."""
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = 'ghcr.io/wkarts/argws-assistant-core:latest'
COMPOSE_IMAGE = '${ASSISTANT_CORE_IMAGE:-' + DEFAULT_IMAGE + '}'


def lock(root=ROOT):
    value = json.loads((Path(root)/'deploy/assistant-image.lock.json').read_text())
    if (value.get('protocol') != '1.0'
        or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value.get('sdk', ''))
        or not re.fullmatch(r'ghcr\.io/wkarts/argws-assistant-core@sha256:[a-f0-9]{64}', value.get('image', ''))
        or not re.fullmatch(r'[a-f0-9]{40}', value.get('revision', ''))
        or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?', value.get('version', ''))):
        raise ValueError('Pacote do Assistant Core inválido: versão, protocolo e digest são obrigatórios.')
    return value


def offline_reference(root=ROOT):
    value = lock(root)
    return value['image'].split('@')[0] + ':' + value['version']


def prepare_image(root=ROOT):
    """Obtain the pinned dependency before any --pull never acceptance."""
    value = lock(root)
    command = ['docker', 'image', 'inspect', value['image']]
    found = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if found.returncode:
        pulled = subprocess.run(['docker', 'pull', value['image']],
                                capture_output=True, text=True, timeout=300)
        if pulled.returncode:
            raise RuntimeError('Download da imagem fixada do Assistant Core falhou '
                               f'(código {pulled.returncode}). Confira o acesso de leitura ao GHCR.')
        found = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if found.returncode:
        raise RuntimeError('A imagem fixada do Assistant Core não ficou disponível no daemon.')
    try:
        actual, = json.loads(found.stdout)
        labels = actual.get('Config', {}).get('Labels') or {}
        valid = (value['image'] in actual.get('RepoDigests', [])
                 and labels.get('org.opencontainers.image.revision') == value['revision']
                 and actual.get('Os') == 'linux' and actual.get('Architecture') == 'amd64'
                 and re.fullmatch(r'sha256:[a-f0-9]{64}', actual.get('Id', '')))
    except (ValueError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise RuntimeError('Digest, origem ou plataforma do Assistant Core diverge do pacote.')
    return {**value, 'image_id': actual['Id']}


def service(root=ROOT):
    lock(root)  # Preserve validation of the SDK/offline dependency manifest.
    return {'image': COMPOSE_IMAGE, 'pull_policy': 'always', 'init': True,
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


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare-image'])
    parser.parse_args()
    print(json.dumps(prepare_image()))
