"""Cria os pacotes nativos do cliente já publicado e autocontido."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
VERSION = ET.parse(HERE.parent / 'Desktop/Escriture.Monitor.csproj').findtext('.//Version')


def build(source, output, platform):
    source, output = source.resolve(), output.resolve()
    if not (source / 'escriture-monitor').is_file():
        raise ValueError('Execute dotnet publish para a arquitetura do pacote.')
    linux = platform == 'linux-amd64'
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'root'
        prefix = root / ('usr' if linux else 'usr/local')
        binaries = prefix / 'bin'
        binaries.mkdir(parents=True)
        app = prefix / 'lib/escriture-monitor'
        shutil.copytree(source, app, ignore=shutil.ignore_patterns('*.pdb'))
        os.chmod(app / 'escriture-monitor', 0o755)
        launcher = binaries / 'escriture-monitor'
        launcher.write_text(f'#!/bin/sh\nexec /{app.relative_to(root)}/escriture-monitor "$@"\n')
        launcher.chmod(0o755)
        service = binaries / 'escriture-monitor-servico'
        shutil.copyfile(HERE / 'servico.sh', service)
        service.chmod(0o755)
        if linux:
            control = root / 'DEBIAN'
            control.mkdir()
            (control / 'control').write_text(
                f'Package: escriture-monitor\nVersion: {VERSION}\nArchitecture: amd64\n'
                'Maintainer: Escriture\nSection: utils\nPriority: optional\n'
                'Depends: libc6, libgcc-s1, libstdc++6, zlib1g, libssl3 | libssl3t64, libicu70 | libicu72 | libicu74 | libicu76 | libicu78\n'
                'Description: Monitor de documentos fiscais do Escriture\n')
            subprocess.run(['dpkg-deb', '--root-owner-group', '-Zgzip', '--build', root, output], check=True)
        else:
            arch = 'arm64' if platform == 'macos-arm64' else 'x86_64'
            actual = subprocess.check_output(['lipo', '-archs', app / 'escriture-monitor'], text=True).split()
            if actual != [arch]:
                raise ValueError(f'Executável macOS para {actual}; esperado {arch}.')
            subprocess.run(['pkgbuild', '--root', root, '--install-location', '/', '--ownership', 'recommended',
                            '--identifier', 'br.com.escriture.monitor', '--version', VERSION, output], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('linux-amd64', 'macos-arm64', 'macos-x64'))
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    options = parser.parse_args()
    build(options.source, options.output, options.platform)
