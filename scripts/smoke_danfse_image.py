"""Build the application locally and prove DANFSe assets in a clean container."""
import os
from pathlib import Path
import subprocess

from build_images import build_args
from image_tools import ROOT, image_plan, load_catalog


def main():
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    manifest = image_plan((ROOT / 'VERSION').read_text().strip(), 'develop', revision)
    catalog = load_catalog()
    for name in ('base', 'app'):
        image = manifest['images'][name]
        if name == 'base' and subprocess.run(['docker', 'pull', image['reference']]).returncode == 0:
            continue
        command = ['docker', 'buildx', 'build', '--load', '--platform', 'linux/amd64',
                   '-f', image['dockerfile'], '-t', image['reference']]
        for key, value in build_args(name, manifest, catalog, publish=False).items():
            command.extend(['--build-arg', f'{key}={value}'])
        subprocess.run([*command, '.'], check=True)
    output = Path('artifacts/danfse-image/DANFSe-sintetico.pdf')
    output.parent.mkdir(parents=True, exist_ok=True)
    code = """
import sys
from pathlib import Path
from app.auxiliary import render_danfe
license = Path('/app/app/data/danfse-fonts/LICENSE.txt')
assert 'SIL OPEN FONT LICENSE' in license.read_text(encoding='utf-8')
pdf, renderer = render_danfe(sys.stdin.buffer.read())
assert renderer == 'Escritura/DANFSe-conferencia-v2'
assert all(font in pdf for font in (b'LiberationSans', b'LiberationSans-Bold', b'/FontFile2'))
sys.stdout.buffer.write(pdf)
"""
    with (ROOT / 'tests/fixtures/danfse_synthetic.xml').open('rb') as sample, output.open('wb') as pdf:
        subprocess.run(['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--read-only',
                        '--tmpfs', '/tmp:rw,nosuid,nodev', '-i', manifest['images']['app']['reference'],
                        'python', '-c', code], stdin=sample, stdout=pdf, check=True)
    if github_output := os.environ.get('GITHUB_OUTPUT'):
        with Path(github_output).open('a', encoding='utf-8') as stream:
            print(f"image={manifest['images']['app']['reference']}", file=stream)


if __name__ == '__main__':
    main()
