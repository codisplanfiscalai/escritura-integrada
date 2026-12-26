"""Offline private-state snapshots; restore never resumes approved work automatically."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from zipfile import ZipFile, ZIP_STORED

MAX_BYTES = 512 * 1024 * 1024


def _hash(path):
    with Path(path).open('rb') as file: return hashlib.file_digest(file, 'sha256').hexdigest()


def capture(root, output):
    root, output = Path(root), Path(output)
    if not (root/'assistant.sqlite').exists(): return None
    if root.is_symlink() or any((root/name).is_symlink() for name in ('assistant.sqlite', 'vault.key', 'originals')):
        raise ValueError('ASSISTANT_STATE_SYMLINK')
    with tempfile.TemporaryDirectory(prefix='assistant-snapshot-', dir=output.parent) as temp:
        temp = Path(temp)
        target = temp/'assistant.sqlite'
        with sqlite3.connect((root/'assistant.sqlite').resolve().as_uri()+'?mode=ro', uri=True) as source, sqlite3.connect(target) as destination:
            source.backup(destination)
            if destination.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise ValueError('ASSISTANT_STATE_INTEGRITY')
            if destination.execute('PRAGMA user_version').fetchone()[0] != 1: raise ValueError('ASSISTANT_STATE_VERSION')
            application = destination.execute("SELECT value FROM metadata WHERE key='application'").fetchone()[0]
            # Sessions/approvals are not portable authorizations. Existing native
            # receipts remain available for explicit reconciliation after login.
            destination.execute("UPDATE objects SET private=json_remove(private,'$.binding') WHERE kind IN ('operation','monitor')")
            destination.execute("""UPDATE objects SET state=CASE WHEN state='executing' THEN 'uncertain' ELSE 'blocked' END,
                body=json_set(body,'$.error',json('{"code":"restore_review","detail":"Restauração exige nova revisão e autenticação."}')),
                lease=NULL,lease_until=NULL,revision=revision+1 WHERE kind='operation' AND state IN ('pending','queued','executing','paused')""")
            destination.execute("UPDATE objects SET state='paused',lease=NULL,lease_until=NULL,revision=revision+1 WHERE kind='monitor' AND state!='closed'")
            keys = {json.loads(row[0]).get('key') for row in destination.execute("SELECT private FROM objects WHERE kind IN ('attachment','artifact')")}
            destination.commit()
        files = {'assistant.sqlite': target, 'vault.key': root/'vault.key'}
        for key in keys:
            if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{64}', key): raise ValueError('ASSISTANT_REFERENCE_INVALID')
            files['originals/'+key] = root/'originals'/key
        if len(files) > 100002 or any(p.is_symlink() or not p.is_file() for p in files.values()):
            raise ValueError('ASSISTANT_ORIGINAL_MISSING')
        if sum(p.stat().st_size for p in files.values()) > MAX_BYTES: raise ValueError('ASSISTANT_BACKUP_SIZE')
        manifest = {'format': 'assistant-private-v1', 'application': application, 'core_version': '0.3.0',
                    'tasks_require_review': True, 'files': {name: {'size': path.stat().st_size, 'sha256': _hash(path)} for name, path in files.items()}}
        with ZipFile(output, 'x', ZIP_STORED) as archive:
            os.chmod(output, 0o600)
            for name, path in files.items(): archive.write(path, name)
            archive.writestr('manifest.json', json.dumps(manifest, sort_keys=True))
        return {'sha256': _hash(output), 'size': output.stat().st_size, 'format': manifest['format'], 'application': application}


def restore(source, destination, application, expected_hash=None):
    source, destination = Path(source), Path(destination)
    if source.stat().st_size > MAX_BYTES+32*1024*1024 or (expected_hash and _hash(source) != expected_hash):
        raise ValueError('ASSISTANT_BACKUP_INTEGRITY')
    if destination.exists(): raise ValueError('ASSISTANT_RESTORE_REQUIRES_EMPTY_TARGET')
    with ZipFile(source) as archive:
        infos = archive.infolist()
        if len(infos) > 100003 or len({x.filename for x in infos}) != len(infos) or sum(x.file_size for x in infos) > MAX_BYTES+32*1024*1024:
            raise ValueError('ASSISTANT_BACKUP_SIZE')
        if archive.getinfo('manifest.json').file_size > 32*1024*1024: raise ValueError('ASSISTANT_MANIFEST_SIZE')
        manifest = json.loads(archive.read('manifest.json'))
        files = manifest.get('files', {})
        if (manifest.get('format') != 'assistant-private-v1' or manifest.get('application') != application
                or manifest.get('tasks_require_review') is not True or not {'assistant.sqlite', 'vault.key'} <= set(files)
                or set(archive.namelist()) != set(files)|{'manifest.json'}):
            raise ValueError('ASSISTANT_BACKUP_FORMAT')
        if any(name not in {'assistant.sqlite', 'vault.key'} and not re.fullmatch(r'originals/[a-f0-9]{64}', name) for name in files):
            raise ValueError('ASSISTANT_BACKUP_PATH')
        destination.mkdir(mode=0o700, parents=True)
        try:
            for name, expected in files.items():
                path = destination/name
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if archive.getinfo(name).file_size != expected['size']: raise ValueError('ASSISTANT_BACKUP_INTEGRITY')
                with archive.open(name) as incoming, path.open('xb') as output:
                    os.chmod(path, 0o600)
                    shutil.copyfileobj(incoming, output, 1024*1024)
                if _hash(path) != expected['sha256']: raise ValueError('ASSISTANT_BACKUP_INTEGRITY')
            with sqlite3.connect(destination/'assistant.sqlite') as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise ValueError('ASSISTANT_STATE_INTEGRITY')
                if db.execute('PRAGMA user_version').fetchone()[0] != 1: raise ValueError('ASSISTANT_STATE_VERSION')
                if db.execute("SELECT value FROM metadata WHERE key='application'").fetchone()[0] != application: raise ValueError('ASSISTANT_PRODUCT_MISMATCH')
                # Never trust a supplied manifest to assert that tasks were sanitized.
                db.execute("UPDATE objects SET state='blocked',lease=NULL,lease_until=NULL WHERE kind='operation' AND state IN ('pending','queued','executing','paused')")
                db.execute("UPDATE objects SET state='paused',lease=NULL,lease_until=NULL WHERE kind='monitor' AND state!='closed'")
                db.execute("UPDATE objects SET private=json_remove(private,'$.binding') WHERE kind IN ('operation','monitor')")
            return manifest
        except BaseException:
            shutil.rmtree(destination)
            raise
