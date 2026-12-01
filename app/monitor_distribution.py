"""Distribution of the tested Windows Monitor included in this Escriture image."""
import base64
import json
import hashlib
import os
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from . import installers
from .core import DomainError
from .minio_manager import MinioManager


def signing_key(directory):
    path = Path(directory) / 'monitor-distribution-key.pem'
    if not path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        data = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        fd, tmp = tempfile.mkstemp(dir=directory)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp)
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def register(app):
    def current():
        rows = [] if app.state.demo else [r for r in installers.catalog() if r['product'] == 'monitor' and r['platform'] == 'windows-x64']
        if len(rows) != 1:
            raise DomainError('Monitor indisponível nesta distribuição.', 404)
        return rows[0]

    def signed(row):
        key = signing_key(app.state.db.data_dir)
        public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        manifest = json.dumps({k:row[k] for k in ('product','platform','version','sha256','size')}, separators=(',',':'))
        signature = key.sign(manifest.encode(), ec.ECDSA(hashes.SHA256()))
        return dict(manifest=manifest, signature=base64.b64encode(signature).decode(), public_key=base64.b64encode(public).decode())

    @app.get('/distribution/monitor/windows-x64/manifest')
    def manifest():
        return signed(current())

    @app.get('/distribution/monitor/windows-x64/packages/{sha256}')
    def package(sha256: str):
        row = current()
        if row['sha256'] != sha256:
            raise DomainError('Pacote fora da distribuição atual.', 404)
        return FileResponse(installers.BUNDLE / row['name'], filename=row['name'], media_type='application/octet-stream')

    @app.get('/api/downloads/monitor/package/windows-x64')
    def bootstrap(request: Request, origin: str, sha256: str | None = None):
        try:
            url = urlsplit(origin)
            valid = (origin.isascii() and all(ord(c) > 32 and c != chr(92) for c in origin)
                     and url.scheme == 'https' and url.hostname and url.port != 0
                     and url.netloc.lower() == request.headers.get('host', '').lower()
                     and not (url.username or url.password or url.path or url.query or url.fragment))
        except ValueError:
            valid = False
        if not valid:
            raise DomainError('Baixe o Monitor pela origem HTTPS desta instalação.', 422)
        active = current()
        local = not sha256 or sha256 == active['sha256']
        row = active
        if local:
            source = (installers.BUNDLE / row['name']).open('rb')
        else:
            copy = next((item for item in app.state.distribution.published.values()
                         if item.row['product'] == 'monitor' and item.row['platform'] == 'windows-x64'
                         and item.row['sha256'] == sha256), None)
            if not copy:
                raise DomainError('Versão indisponível. Atualize a lista de downloads.', 404)
            row = copy.row
            store = MinioManager.from_env(operational=True)
            if not store or not installers.verified(store, copy.target(store), row):
                raise DomainError('Armazenamento do instalador indisponível.', 503)
            source = store.request('GET', **store.object_args(copy.target(store)))
        with source as stream:
            public_key = signed(active)['public_key']
            with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as temporary:
                name = temporary.name
            try:
                with zipfile.ZipFile(name, 'w', zipfile.ZIP_STORED) as archive:
                    digest = hashlib.sha256()
                    size = 0
                    with archive.open('Escriture-Monitor-Setup.exe', 'w') as executable:
                        while block := stream.read(1024 * 1024):
                            size += len(block)
                            if size > row['size']:
                                raise DomainError('Tamanho do instalador divergente.', 503)
                            digest.update(block)
                            executable.write(block)
                    if size != row['size'] or digest.hexdigest() != row['sha256']:
                        raise DomainError('Integridade do instalador inválida.', 503)
                    archive.writestr('escriture-monitor.json', json.dumps(dict(origin=origin, public_key=public_key)))
            except BaseException:
                os.unlink(name)
                raise
        return FileResponse(name, filename='Escriture-Monitor-Windows-x64.zip', media_type='application/zip',
                            background=BackgroundTask(os.unlink, name), headers={'Cache-Control': 'no-store'})
