"""Confere o executável efetivamente instalado na conta descartável do runner."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    executable = sys.argv[1]
    subprocess.run([executable, '--health'], check=True)
    configured = os.environ.get('ESCRITURA_AGENT_UPDATE_PUBLIC_KEY', '').strip()
    public = base64.b64decode(configured, validate=True) if configured else bytes.fromhex(
        'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'
    )
    with tempfile.TemporaryDirectory() as directory:
        keyfile = Path(directory) / 'distribuidor.pub'
        keyfile.write_text(base64.b64encode(public).decode('ascii'), encoding='ascii')
        command = [executable, '--trust-update-key', keyfile]
        if subprocess.run(command + ['0' * 64]).returncode == 0:
            raise RuntimeError('Impressão digital incorreta foi aceita.')
        fingerprint = hashlib.sha256(public).hexdigest()
        subprocess.run(command + [fingerprint], check=True)
        subprocess.run(command + [fingerprint], check=True)


if __name__ == '__main__':
    main()
