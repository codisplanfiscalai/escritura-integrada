"""Stage the tested Escriture Monitor installer for the portal and release."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def monitor_package(source, root=Path('.')):
    version = ET.parse(root / 'monitor/Desktop/Escriture.Monitor.csproj').findtext('.//Version')
    folder = source / 'Escriture-Monitor-Windows-x64'
    binary = folder / 'Escriture-Monitor-Windows-x64.exe'
    if binary.is_symlink() or not binary.is_file() or not binary.stat().st_size:
        raise ValueError('Instalador do Monitor ausente.')
    with binary.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    if digest != (folder / 'SHA256.txt').read_text(encoding='ascii').strip().lower():
        raise ValueError('Checksum do Monitor divergente.')
    row = dict(product='monitor', version=version, platform='windows-x64',
               name=f'EscritureMonitor-{version}-windows-x64.exe', sha256=digest, size=binary.stat().st_size)
    return binary, row


def prepare(source, output):
    binary, row = monitor_package(source)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(binary, output / row['name'])
    (output / 'index.json').write_text(json.dumps([row], indent=2), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.output)
