"""Confere o executável efetivamente instalado na conta descartável do runner."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def check_crash_recovery(executable, profile, env):
    # Força um journal quente antes de reabrir o núcleo da aplicação instalada.
    db_path = profile / 'escritura-sync.db'
    with sqlite3.connect(db_path) as db:
        db.execute('CREATE TABLE crash_probe(original BLOB)')
        db.executemany('INSERT INTO crash_probe VALUES(zeroblob(3800))', [()] * 60)
    db.close()
    writer = """import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=DELETE')
db.execute('PRAGMA cache_size=4')
db.execute('BEGIN IMMEDIATE')
db.execute('UPDATE crash_probe SET original=randomblob(3800)')
os._exit(7)
"""
    assert subprocess.run([sys.executable, '-c', writer, str(db_path)]).returncode == 7
    assert Path(str(db_path) + '-journal').read_bytes()[:8] != bytes(8)
    subprocess.run([executable, '--mode', 'cli', '--data-dir', str(profile)],
                   env=env, check=True)
    with sqlite3.connect(db_path) as db:
        count = db.execute('SELECT count(*) FROM crash_probe WHERE original=zeroblob(3800)').fetchone()
        assert count == (60,), 'Dados confirmados antes da queda foram alterados.'
    db.close()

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
        check_crash_recovery(executable, Path(local['ESCRITURA_SYNC_DATA_DIR']), local)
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
