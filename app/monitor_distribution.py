"""Distribution of the tested Windows Monitor included in this Escriture image."""
import base64
import json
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
    def bootstrap(request: Request, origin: str):
        # location.origin reflects the public HTTPS address even behind a TLS proxy.
        url = urlsplit(origin)
        if (url.scheme != 'https' or not url.hostname or url.netloc.lower() != request.headers['host'].lower()
                or url.username or url.password or url.path or url.query or url.fragment
                or any(ord(c) <= 32 or c in '\\[]' for c in origin.replace('[','').replace(']',''))):
            raise DomainError('Baixe o Monitor pela origem HTTPS desta instalação.', 422)
        row = current()
        key = signed(row)['public_key']
        fd, name = tempfile.mkstemp(suffix='.zip')
        os.close(fd)
        try:
            with zipfile.ZipFile(name,'w',zipfile.ZIP_STORED) as out:
                out.write(installers.BUNDLE / row['name'], 'Escriture-Monitor-Setup.exe')
                out.writestr('escriture-monitor.json',json.dumps(dict(origin=origin,public_key=key)))
        except BaseException:
            os.unlink(name)
            raise
        return FileResponse(name, filename='Escriture-Monitor-Windows-x64.zip', media_type='application/zip',
                            background=BackgroundTask(os.unlink,name), headers={'Cache-Control':'no-store'})
