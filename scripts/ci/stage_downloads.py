"""Prepare the authenticated Windows Sync download from the tested artifact."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil


SYNC = {'Windows-x64': ('windows-x64', '.exe'), 'macOS-arm64': ('macos-arm64', '.dmg'),
        'macOS-x64': ('macos-x64', '.dmg'), 'Linux-amd64': ('linux-amd64', '.deb')}


def sync_packages(source, sync_version, labels=SYNC):
    packages = []
    for label in labels:
        platform, extension = SYNC[label]
        folder = source / ('Escritura-Sync-' + label)
        files = sorted(folder.glob('*' + extension))
        if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
            raise ValueError(f'Release Sync precisa de um instalador para {label}.')
        path = files[0]
        build_hash = file_digest_for(path)
        expected = dict(line.split('  ', 1)[::-1] for line in (folder / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines())
        if expected.get(path.name) != build_hash:
            raise ValueError(f'Checksum do binário Sync divergente para {label}.')
        packages.append(('sync', sync_version, platform, path, f'EscrituraSync-{sync_version}-{platform}{extension}'))
    return packages


def prepare(source, output, sync_version):
    (product, version, platform, path, name), = sync_packages(source, sync_version, ('Windows-x64',))
    output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, output / name)
    record = dict(product=product, version=version, platform=platform, name=name,
                  size=path.stat().st_size, sha256=file_digest_for(path))
    (output / 'index.json').write_text(json.dumps([record], ensure_ascii=False, indent=2), encoding='utf-8')


def file_digest_for(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sync-version', default=Path('agent/VERSION').read_text().strip())
    args = parser.parse_args()
    prepare(args.source, args.output, args.sync_version)
