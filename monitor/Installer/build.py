"""Package a published, self-contained Windows Monitor using NSIS."""
import argparse
import subprocess
import tempfile
from pathlib import Path, PureWindowsPath

parser = argparse.ArgumentParser()
parser.add_argument('publish', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--makensis', default='makensis')
args = parser.parse_args()
root = args.publish.resolve()
if not (root / 'Escriture.Monitor.exe').is_file():
    parser.error('Execute dotnet publish antes de empacotar.')
with tempfile.TemporaryDirectory() as work:
    manifest = Path(work)/'files.nsh'
    script = []
    for item in sorted(root.rglob('*'), reverse=True):
        relative = str(PureWindowsPath(item.relative_to(root)))
        if '"' in relative or '$' in relative:
            raise ValueError(relative)
        if item.is_dir():
            script.append(f'RMDir "$INSTDIR\\{relative}"')
        elif item.suffix != '.pdb':
            script.append(f'Delete "$INSTDIR\\{relative}"')
    manifest.write_text('\n'.join(script), encoding='utf-8')
    import os
    option = '/D' if os.name == 'nt' else '-D'
    icon = Path(__file__).resolve().parents[1] / 'Desktop' / 'Brand' / 'escriture-monitor.ico'
    subprocess.run([args.makensis, option+'MONITOR_ICON='+str(icon), option+'PUBLISH_FILES='+str(root / '*'), option+'OUTPUT='+str(args.output.resolve()),
                    option+'FILELIST='+str(manifest), str(Path(__file__).with_name('monitor.nsi'))], check=True)
