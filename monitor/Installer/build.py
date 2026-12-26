"""Package a published, self-contained Windows Monitor using NSIS."""
import argparse
import subprocess
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('publish', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--arch', choices=('x64', 'x86'), default='x64')
parser.add_argument('--makensis', default='makensis')
args = parser.parse_args()
root = args.publish.resolve()
if not (root / 'Escriture.Monitor.exe').is_file():
    parser.error('Execute dotnet publish antes de empacotar.')
option = '/D' if os.name == 'nt' else '-D'
icon = Path(__file__).resolve().parents[1] / 'Desktop' / 'Brand' / 'escriture-monitor.ico'
subprocess.run([args.makensis, option+'MONITOR_ARCH='+args.arch, option+'MONITOR_ICON='+str(icon), option+'PUBLISH_FILES='+str(root / '*'),
                option+'OUTPUT='+str(args.output.resolve()), str(Path(__file__).with_name('monitor.nsi'))], check=True)
