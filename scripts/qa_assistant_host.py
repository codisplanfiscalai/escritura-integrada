"""Real host Compose + published Core, including offline load and manual outage."""
import json
from pathlib import Path
import subprocess
import tempfile

from assistant_distribution import offline_reference, prepare_image
from build_images import assert_identity, build_args, inspect_image
from export_images import image_id
from image_tools import ROOT, image_plan, load_catalog
from smoke_images import smoke_fresh_minio


def main():
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    manifest = image_plan((ROOT / 'VERSION').read_text().strip(), 'develop', revision)
    catalog = load_catalog()
    core = prepare_image()
    for name in ('base', 'postgres', 'minio', 'pgadmin', 'opens3', 'app'):
        image = manifest['images'][name]
        if name != 'app' and subprocess.run(['docker', 'pull', image['reference']]).returncode == 0:
            assert_identity(name, image, inspect_image(image['reference']), revision)
            continue
        command = ['docker', 'buildx', 'build', '--load', '--platform', 'linux/amd64',
                   '-f', image['dockerfile'], '-t', image['reference']]
        for key, value in build_args(name, manifest, catalog, publish=False).items():
            command.extend(['--build-arg', f'{key}={value}'])
        subprocess.run([*command, '.'], check=True)
    smoke_fresh_minio(manifest['images'])
    reference = offline_reference()
    subprocess.run(['docker', 'tag', core['image'], reference], check=True)
    with tempfile.TemporaryDirectory(prefix='assistant-native-offline-') as temporary:
        archive = Path(temporary) / 'core.tar'
        subprocess.run(['docker', 'save', '-o', str(archive), reference], check=True)
        subprocess.run(['docker', 'image', 'rm', reference], check=True)
        if subprocess.run(['docker', 'image', 'inspect', reference], capture_output=True).returncode == 0:
            raise RuntimeError('A referência offline ainda estava presente antes da recarga.')
        subprocess.run(['docker', 'load', '-i', str(archive)], check=True)
        if image_id(reference) != core['image_id']:
            raise RuntimeError('O Core recarregado diverge da imagem publicada conferida.')
        smoke_fresh_minio(manifest['images'], offline=True)
    output = ROOT / 'qa-artifacts/assistant-package/native-host.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        'status': 'passed', 'host_revision': revision, 'core': core,
        'normal_compose': True, 'native_administration_to_core': True,
        'manual_during_outage': True, 'offline_load_verified': True,
        'synthetic_only': True, 'paid_api_calls': 0,
    }, indent=2) + '\n')
    print('Host + Core: Compose normal, API nativa, indisponibilidade e carga offline aprovados.')


if __name__ == '__main__':
    main()
