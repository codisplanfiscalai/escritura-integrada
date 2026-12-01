"""Versioned installers served from the running image and mirrored to private MinIO."""
import asyncio
from hashlib import file_digest
import json
from pathlib import Path
import re
from types import SimpleNamespace
from threading import Lock
import logging

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from .core import DomainError, audit
from .installer_retention import inventory, plan
from .minio_manager import MinioManager

BUNDLE = Path(__file__).parent / 'data' / 'downloads'
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,139}\.(?:exe|pkg|dmg|deb|zip)')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?')
PLATFORMS = ('windows-x64', 'windows-x86', 'macos-arm64', 'macos-x64', 'linux-amd64')
PRODUCTS = ('escritura', 'monitor')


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
        with store.request('HEAD', **store.object_args(target)) as reply:
            return (reply.getheader('x-amz-meta-sha256') == row['sha256']
                    and reply.getheader('Content-Length') == str(row['size']))
    except DomainError:
        return False


def upload_missing(store, root, rows, existing):
    published = {copy.row['name'] for copy in existing if copy.latest}
    changed = False
    for row in rows:
        target = target_for(store, row)
        if row['name'] in published:
            continue
        changed = True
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
    return changed


class Distribution:
    def __init__(self, db=None):
        self.db = db
        self.lock = Lock()
        self.published = {}

    def refresh(self, root, *, publish=False, clean=False, actor='sistema'):
        store = MinioManager.from_env(operational=True)
        if not store or not store.protected_bucket:
            return {'configured': False}
        rows = catalog(root)
        with self.lock:
            try:
                copies = inventory(store)
            except DomainError:
                # An installation with a write-only publisher still gets its bundled files.
                if publish:
                    upload_missing(store, root, rows, [])
                raise
            if publish and upload_missing(store, root, rows, copies):
                copies = inventory(store)
            retained, obsolete, report = plan(copies, rows)
            self.published = {copy.row['name']: copy for copy in retained} if report['ready'] else {}
            if clean and report['ready'] and obsolete:
                removed = []
                try:
                    for copy in sorted(obsolete, key=lambda obj: obj.latest):
                        store.delete(copy.target(store))
                        removed.append(copy)
                finally:
                    if self.db:
                        with self.db.transaction() as conn:
                            audit(conn, None, actor, 'limpeza', 'installer_retention', store.protected_bucket, {
                                'removed': len(removed), 'bytes': sum(c.row['size'] for c in removed),
                                'versions': sorted({c.row['product']+' '+c.row['version'] for c in removed}),
                                'complete': len(removed) == len(obsolete)})
                _, _, report = plan(inventory(store), rows)
            return {'configured': True, **report}

    def files(self, local):
        result = {r['name']: r for r in local}
        result.update({name: copy.row for name, copy in self.published.items()})
        return list(result.values())


def mirror(root=None):
    return Distribution().refresh(BUNDLE if root is None else root, publish=True, clean=True)


async def publish_to_minio(distribution):
    if not (BUNDLE / 'index.json').is_file():
        return
    for attempt in range(5):
        try:
            await asyncio.to_thread(distribution.refresh, BUNDLE, publish=True, clean=True)
            return
        except (OSError, DomainError, ValueError) as exc:
            if attempt == 4:
                logging.getLogger(__name__).warning('Publicação ou retenção dos instaladores indisponível: %s', exc)
            else:
                await asyncio.sleep(15 * (attempt + 1))


def register(application):
    router = APIRouter(prefix='/api/downloads')
    db = application.state.db
    distribution = Distribution(db)
    application.state.distribution = distribution

    @router.get('')
    def list_downloads():
        local = [] if application.state.demo else catalog()
        return {'files': distribution.files(local), 'bundled': [item['name'] for item in local]}

    def audit_report(clean, request):
        if application.state.demo:
            return {'configured': False, 'history': []}
        result = distribution.refresh(BUNDLE, clean=clean, actor=request.state.session['user']['username'])
        with db.read() as conn:
            entries = conn.execute("SELECT actor,created_at,details_json FROM audit "
                "WHERE entity='installer_retention' ORDER BY id DESC LIMIT 30").fetchall()
        result['history'] = [{'actor': row['actor'], 'date': row['created_at'], **json.loads(row['details_json'])}
                             for row in entries]
        return result

    @router.get('/retention')
    def audit_downloads(request: Request):
        return audit_report(False, request)

    @router.post('/retention')
    def cleanup_downloads(request: Request):
        return audit_report(True, request)

    @router.get('/{filename}')
    def download(filename: str, sha256: str | None = None):
        local = next((item for item in catalog() if item['name'] == filename), None) if not application.state.demo else None
        published = distribution.published.get(filename)
        row = published.row if published else local
        if row is None:
            raise DomainError('Instalador indisponível.', 404)
        if sha256 and sha256 != row['sha256']:
            raise DomainError('O catálogo mudou. Atualize a lista de downloads.', 409)
        store = MinioManager.from_env(operational=True)
        if store and store.protected_bucket:
            target = published.target(store) if published else target_for(store, row)
            if verified(store, target, row):
                try:
                    return store.download(target)
                except DomainError:
                    pass
        if local and local['sha256'] == row['sha256']:
            return FileResponse(BUNDLE / row['name'], media_type='application/octet-stream', filename=row['name'])
        raise DomainError('O instalador está no MinIO. Tente novamente quando o armazenamento estiver disponível.', 503)

    application.include_router(router)
