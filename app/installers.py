"""Versioned installers served from the running image and mirrored to private MinIO."""
import asyncio
from hashlib import file_digest
import json
from pathlib import Path
import re
from types import SimpleNamespace

from fastapi import APIRouter
from fastapi.responses import FileResponse

from .core import DomainError

BUNDLE = Path(__file__).parent / 'data' / 'downloads'
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,139}\.(?:exe|pkg|dmg|deb|zip)')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?')
PLATFORMS = ('windows-x64', 'macos-arm64', 'macos-x64', 'linux-amd64')
PRODUCTS = ('escritura', 'sync')


def catalog(root=None):
    root = BUNDLE if root is None else root
    manifest = root / 'index.json'
    if not manifest.is_file():
        return []
    rows = json.loads(manifest.read_text(encoding='utf-8'))
    seen = set()
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError('Catálogo de instaladores inválido.')
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Catálogo de instaladores inválido.')
        name = row.get('name', '')
        path = root / name
        if (not NAME.fullmatch(name) or name in seen
                or row.get('product') not in PRODUCTS or row.get('platform') not in PLATFORMS
                or not VERSION.fullmatch(row.get('version', ''))
                or not re.fullmatch('[0-9a-f]{64}', row.get('sha256', ''))
                or type(row.get('size')) is not int or not 0 < row['size'] < 2 * 1024**3
                or path.is_symlink() or not path.is_file() or path.stat().st_size != row['size']):
            raise ValueError('Instalador ou metadados inválidos.')
        seen.add(name)
    return rows


def target_for(store, row):
    return SimpleNamespace(bucket=store.protected_bucket,
                           key=f"distribution/{row['product']}/{row['version']}/{row['sha256']}/{row['name']}",
                           version_id=None)


def verified(store, target, row):
    try:
        with store.request('HEAD', bucket=target.bucket, key=target.key) as reply:
            return (reply.getheader('x-amz-meta-sha256') == row['sha256']
                    and reply.getheader('Content-Length') == str(row['size']))
    except DomainError:
        return False


def mirror(root=None):
    from .minio_manager import MinioManager
    store = MinioManager.from_env(operational=True)
    if store is None or not store.protected_bucket:
        return
    root = BUNDLE if root is None else root
    for row in catalog(root):
        target = target_for(store, row)
        if verified(store, target, row):
            continue
        with (root / row['name']).open('rb') as source:
            if file_digest(source, 'sha256').hexdigest() != row['sha256']:
                raise ValueError('O hash do instalador empacotado não confere.')
            source.seek(0)
            headers = {'content-length': str(row['size']), 'content-type': 'application/octet-stream',
                       'if-none-match': '*', 'x-amz-meta-sha256': row['sha256']}
            try:
                with store.request('PUT', bucket=target.bucket, key=target.key, body=source,
                                   body_sha=row['sha256'], extra=headers):
                    pass
            except DomainError:
                if not verified(store, target, row):
                    raise


async def publish_to_minio():
    if not (BUNDLE / 'index.json').is_file():
        return
    for attempt in range(5):
        try:
            await asyncio.to_thread(mirror)
            return
        except (OSError, DomainError, ValueError):
            if attempt == 4:
                import logging
                logging.getLogger(__name__).warning('A cópia dos instaladores para o MinIO ficou indisponível.')
            else:
                await asyncio.sleep(15 * (attempt + 1))


def register(application):
    router = APIRouter(prefix='/api/downloads')

    @router.get('')
    def list_downloads():
        return {'files': [] if application.state.demo else catalog()}

    @router.get('/{filename}')
    def download(filename: str):
        from .minio_manager import MinioManager
        row = next((item for item in catalog() if item['name'] == filename), None) if not application.state.demo else None
        if row is None:
            raise DomainError('Instalador indisponível.', 404)
        store = MinioManager.from_env(operational=True)
        if store and store.protected_bucket:
            target = target_for(store, row)
            if verified(store, target, row):
                try:
                    return store.download(target)
                except DomainError:
                    pass
        return FileResponse(BUNDLE / row['name'], media_type='application/octet-stream', filename=row['name'])

    application.include_router(router)
