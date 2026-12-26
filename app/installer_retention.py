"""Inventory only the object names produced by the distribution packager."""
from collections import defaultdict
from dataclasses import dataclass
import re
from types import SimpleNamespace
from urllib.parse import unquote

from .core import DomainError
from .maintenance import version_key

SUFFIXES = {
    'monitor': {'windows-x64.exe': 'windows-x64', 'windows-x86.exe': 'windows-x86'},
    'sync': {'windows-x64.exe': 'windows-x64', 'macos-arm64.dmg': 'macos-arm64',
             'macos-x64.dmg': 'macos-x64', 'linux-amd64.deb': 'linux-amd64'},
    'escritura': {'windows-x64-setup.exe': 'windows-x64', 'windows-x64.zip': 'windows-x64',
                  'macos-arm64.pkg': 'macos-arm64', 'macos-x64.pkg': 'macos-x64'},
}
PREFIX = {'monitor': 'EscritureMonitor-', 'sync': 'EscrituraSync-', 'escritura': 'EscrituraIntegrada-'}


@dataclass(frozen=True)
class Copy:
    key: str
    version_id: str | None
    latest: bool
    modified: str
    row: dict

    def target(self, store):
        return SimpleNamespace(bucket=store.protected_bucket, key=self.key, version_id=self.version_id)


def artifact(key):
    parts = key.split('/')
    if len(parts) != 5 or parts[0] != 'distribution':
        return None
    _, product, version, sha, name = parts
    if product not in PREFIX or len(version) > 60 or not re.fullmatch(r'[0-9a-f]{64}', sha):
        return None
    try:
        version_key(version)
    except RuntimeError:
        return None
    for suffix, platform in SUFFIXES[product].items():
        if name == f'{PREFIX[product]}{version}-{suffix}':
            return dict(product=product, version=version, platform=platform, name=name, sha256=sha)
    return None


def inventory(store):
    bucket = store.protected_bucket
    versioned = store.version_status(SimpleNamespace(bucket=bucket))['status'] in ('Enabled', 'Suspended')
    query = {'prefix': 'distribution/', 'max-keys': '500', 'encoding-type': 'url'}
    query.update({'versions': ''} if versioned else {'list-type': '2'})
    copies = []
    markers = set()
    while True:
        root = store.xml(bucket=bucket, query=query)
        for node in root.findall('Version' if versioned else 'Contents'):
            key = unquote(node.findtext('Key', ''))
            row = artifact(key)
            if row is None:
                continue
            version_id = node.findtext('VersionId') if versioned else None
            if versioned and not version_id:
                raise DomainError('MinIO omitiu a versão de um objeto.', 502)
            # This metadata was written by the publisher since the first distribution.
            try:
                with store.request('HEAD', bucket=bucket, key=key,
                                   query={'versionId': version_id} if versioned else {}) as reply:
                    if reply.getheader('x-amz-meta-sha256') != row['sha256']:
                        continue
                    raw_size = reply.getheader('Content-Length')
                    if not raw_size or not raw_size.isdigit() or raw_size != node.findtext('Size'):
                        continue
                    size = int(raw_size)
                    if not 0 < size < 2 * 1024**3:
                        continue
                    row['size'] = size
            except DomainError as exc:
                if exc.status == 404:
                    continue
                raise
            latest = not versioned or node.findtext('IsLatest') == 'true'
            copies.append(Copy(key, version_id, latest, node.findtext('LastModified', ''), row))
        if root.findtext('IsTruncated') == 'false':
            return copies
        if root.findtext('IsTruncated') != 'true':
            raise DomainError('Inventário de downloads incompleto.', 502)
        if versioned:
            marker = (unquote(root.findtext('NextKeyMarker', '')), root.findtext('NextVersionIdMarker', ''))
            query.update({'key-marker': marker[0], 'version-id-marker': marker[1]})
        else:
            marker = (root.findtext('NextContinuationToken', ''),)
            query['continuation-token'] = marker[0]
        if not marker[0] or marker in markers:
            raise DomainError('O MinIO não avançou a página do inventário.', 502)
        markers.add(marker)


def plan(copies, bundle):
    """Keep one published payload per filename across the two latest distinct Sync versions."""
    current = {row['name']: row for row in bundle}
    published = {}
    for copy in sorted(copies, key=lambda item: (item.modified, item.key), reverse=True):
        if copy.latest:
            published.setdefault(copy.row['name'], copy)
    active = {row['product'] for row in bundle}
    versions = defaultdict(set)
    for copy in published.values():
        versions[copy.row['product']].add(copy.row['version'])
    keep = {product: sorted(versions[product], key=version_key, reverse=True)[:2] for product in active}
    ready = bool(current) and current.keys() <= published.keys()
    # A rollback can still serve its image. An older writer must never retire a newer release.
    for product in active:
        image_version = max((version_key(r['version']) for r in bundle if r['product'] == product))
        if keep[product] and version_key(keep[product][0]) > image_version:
            ready = False
    files, obsolete = [], []
    groups = {}
    for copy in copies:
        r = copy.row
        retained = (published.get(r['name']) is copy and r['version'] in keep.get(r['product'], ()))
        if retained:
            files.append(copy)
        else:
            obsolete.append(copy)
        key = (r['product'], r['version'])
        group = groups.setdefault(key, dict(product=r['product'], version=r['version'], files=0, size=0,
                                            removable=0, removable_bytes=0))
        group['files'] += 1
        group['size'] += r['size']
        if not retained:
            group['removable'] += 1
            group['removable_bytes'] += r['size']
    return files, obsolete, {'ready': ready, 'groups': sorted(groups.values(),
                              key=lambda v:(v['product'], version_key(v['version'])), reverse=True),
                              'bytes': sum(c.row['size'] for c in copies),
                              'removable_bytes': sum(c.row['size'] for c in obsolete),
                              'removable': len(obsolete)}
