"""Prepare the authenticated Sync downloads from the tested artifacts."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


SYNC = {'Windows-x64': ('windows-x64', '.exe'), 'macOS-arm64': ('macos-arm64', '.dmg'),
        'macOS-x64': ('macos-x64', '.dmg'), 'Linux-amd64': ('linux-amd64', '.deb')}


def sync_packages(source, sync_version):
    packages = []
    for label, (platform, extension) in SYNC.items():
        folder = source / ('Escritura-Sync-' + label)
        files = sorted(folder.glob('*' + extension))
        if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
            raise ValueError(f'Release Sync precisa de um instalador para {label}.')
        path = files[0]
        if platform == 'windows-x64' and path.name != f'Escritura Sync_{sync_version}_x64-setup.exe':
            raise ValueError(f'O NSIS Windows não corresponde à versão {sync_version} do catálogo Downloads.')
        build_hash = file_digest_for(path)
        expected = dict(line.split('  ', 1)[::-1] for line in (folder / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines())
        if expected.get(path.name) != build_hash:
            raise ValueError(f'Checksum do binário Sync divergente para {label}.')
        packages.append(('sync', sync_version, platform, path, f'EscrituraSync-{sync_version}-{platform}{extension}'))
    return packages


def prepare(source, output, sync_version, monitor=False):
    packages = sync_packages(source, sync_version)
    if monitor:
        version = ET.parse('monitor/Desktop/Escriture.Monitor.csproj').findtext('.//Version')
        path = source / 'Escriture-Monitor-Windows-x64' / 'Escriture-Monitor-Windows-x64.exe'
        if not path.is_file() or path.is_symlink():
            raise ValueError('Instalador do Monitor ausente.')
        packages.append(('monitor', version, 'windows-x64', path, f'EscritureMonitor-{version}-windows-x64.exe'))
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for product, version, platform, path, name in packages:
        shutil.copyfile(path, output / name)
        records.append(dict(product=product, version=version, platform=platform, name=name,
                            size=path.stat().st_size, sha256=file_digest_for(path)))
    (output / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')


def file_digest_for(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sync-version', default=Path('agent/VERSION').read_text().strip())
    parser.add_argument('--monitor', action='store_true')
    args = parser.parse_args()
    prepare(args.source, args.output, args.sync_version, args.monitor)
