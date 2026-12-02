"""Stage the tested Escriture Monitor installer for the portal and release."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


PACKAGES = {
    'windows-x64': ('Windows-x64', '.exe'),
    'windows-x86': ('Windows-x86', '.exe'),
    'linux-amd64': ('Linux-amd64', '.deb'),
    'macos-arm64': ('macOS-arm64', '.pkg'),
    'macos-x64': ('macOS-x64', '.pkg'),
}
BUNDLED = ('windows-x64', 'windows-x86')


def monitor_package(source, root=Path('.'), platform='windows-x64'):
    version = ET.parse(root / 'monitor/Desktop/Escriture.Monitor.csproj').findtext('.//Version')
    label, suffix = PACKAGES[platform]
    folder = source / f'Escriture-Monitor-{label}'
    binary = folder / (folder.name + suffix)
    if binary.is_symlink() or not binary.is_file() or not binary.stat().st_size:
        raise ValueError('Instalador do Monitor ausente.')
    with binary.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    if digest != (folder / 'SHA256.txt').read_text(encoding='ascii').strip().lower():
        raise ValueError('Checksum do Monitor divergente.')
    row = dict(product='monitor', version=version, platform=platform,
               name=f'EscritureMonitor-{version}-{platform}{suffix}', sha256=digest, size=binary.stat().st_size)
    return binary, row


def prepare(source, output):
    packages = [monitor_package(source, platform=p) for p in BUNDLED]
    output.mkdir(parents=True, exist_ok=True)
    for binary, row in packages:
        shutil.copyfile(binary, output / row['name'])
    (output / 'index.json').write_text(json.dumps([row for _, row in packages], indent=2), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.output)
