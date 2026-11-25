"""Prepare the authenticated download catalog from this release's tested artifacts."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil


SYNC = {'Windows-x64': ('windows-x64', '.exe'), 'macOS-arm64': ('macos-arm64', '.dmg'),
        'macOS-x64': ('macos-x64', '.dmg'), 'Linux-amd64': ('linux-amd64', '.deb')}


def sync_packages(source, sync_version):
    packages = []
    for label, (platform, extension) in SYNC.items():
        folder = source / ('Escritura-Sync-' + label)
        files = sorted(folder.glob('*' + extension))
        if len(files) != 1:
            raise ValueError(f'Release Sync precisa de um instalador para {label}.')
        path = files[0]
        build_hash = file_digest_for(path)
        expected = dict(line.split('  ', 1)[::-1] for line in (folder / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines())
        if expected.get(path.name) != build_hash:
            raise ValueError(f'Checksum do binário Sync divergente para {label}.')
        packages.append(('sync', sync_version, platform, path, f'EscrituraSync-{sync_version}-{platform}{extension}'))
    return packages


def prepare(source, output, version, sync_version, full=True):
    packages = sync_packages(source, sync_version)
    if full:
        prefix = 'EscrituraIntegrada-' + version
        windows = source / 'windows-dist'
        packages.extend(('escritura', version, 'windows-x64', windows / (prefix + suffix), prefix + suffix)
                        for suffix in ('-windows-x64-setup.exe', '-windows-x64.zip'))
        for arch in ('arm64', 'x64'):
            name = prefix + '-macos-' + arch + '.pkg'
            packages.append(('escritura', version, 'macos-' + arch, source / ('macos-' + arch + '-dist') / name, name))
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for product, release, platform, path, name in packages:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Instalador ausente para {product} em {platform}.')
        shutil.copyfile(path, output / name)
        records.append(dict(product=product, version=release, platform=platform, name=name,
                            size=path.stat().st_size, sha256=file_digest_for(path)))
    (output / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')


def file_digest_for(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sync-version', default=Path('agent/VERSION').read_text().strip())
    parser.add_argument('--sync-only', action='store_true')
    args = parser.parse_args()
    prepare(args.source, args.output, args.version, args.sync_version, not args.sync_only)
