"""Confere o executável efetivamente instalado na conta descartável do runner."""
import base64
import hashlib
import json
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
        local=dict(os.environ, ESCRITURA_SYNC_DATA_DIR=str(Path(directory)/'perfil'))
        user=json.dumps({"login":"teste","password":"Senha-local-de-aceite-93!"}).encode()
        subprocess.run([executable,'--create-admin'],env=local,input=user,check=True)
        keyfile = Path(directory) / 'distribuidor.pub'
        keyfile.write_text(base64.b64encode(public).decode('ascii'), encoding='ascii')
        command = [executable, '--trust-update-key', keyfile]
        if subprocess.run(command + ['0' * 64],env=local,input=user).returncode == 0:
            raise RuntimeError('Impressão digital incorreta foi aceita.')
        fingerprint = hashlib.sha256(public).hexdigest()
        subprocess.run(command + [fingerprint], env=local,input=user,check=True)
        subprocess.run(command + [fingerprint], env=local,input=user,check=True)


if __name__ == '__main__':
    main()
