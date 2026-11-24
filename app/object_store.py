"""Immutable company files in MinIO, with their transactional recovery copy in PostgreSQL."""
import argparse
import hashlib
import http.client
import json
import os
import re
import time
from urllib.parse import urlsplit

from .backup_providers import s3_headers
from .core import DomainError


def configured(backend):
    return getattr(backend, 'backend', '') == 'postgresql' and bool(os.getenv('ESCRITURA_MINIO_ENDPOINT'))


def object_key(row):
    digest = row['sha256']
    if row['category'] not in {'originals', 'auxiliary', 'audit', 'reports'} or not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('Identidade de arquivo inválida.')
    return f"companies/{int(row['company_id'])}/{int(row['year'])}/{row['category']}/{digest}"


class MinioFiles:
    def __init__(self):
        endpoint = urlsplit(os.environ.get('ESCRITURA_MINIO_ENDPOINT', ''))
        self.bucket = os.environ.get('ESCRITURA_MINIO_BUCKET', '')
        self.secret = dict(access_key_id=os.environ.get('ESCRITURA_MINIO_ACCESS_KEY', ''),
                           secret_access_key=os.environ.get('ESCRITURA_MINIO_SECRET_KEY', ''))
        if (endpoint.scheme not in ('http','https') or not endpoint.hostname or endpoint.username is not None
                or endpoint.query or endpoint.fragment or endpoint.path not in ('', '/')
                or not re.fullmatch('[a-z0-9][a-z0-9-]{1,61}[a-z0-9]', self.bucket)
                or not all(self.secret.values())):
            raise DomainError('Confira endpoint, bucket e credencial de arquivos do MinIO.', 503, 'minio_config')
        self.endpoint = endpoint

    def request(self, method, key='', content=b'', limit=0, extra=None):
        path = '/' + self.bucket + ('/' + key if key else '')
        digest = hashlib.sha256(content).hexdigest()
        headers = s3_headers(method, path, self.endpoint.netloc, 'us-east-1', self.secret, digest, extra or {})
        connection_type = http.client.HTTPSConnection if self.endpoint.scheme == 'https' else http.client.HTTPConnection
        conn = connection_type(self.endpoint.hostname, self.endpoint.port, timeout=30)
        try:
            conn.request(method, path, content, headers)
            response = conn.getresponse()
            data = response.read(limit + 1) if response.status == 200 and method == 'GET' else b''
            return response.status, data
        except (OSError, http.client.HTTPException) as exc:
            raise DomainError('MinIO indisponível. Confira o serviço e a rede interna.', 503, 'minio_unavailable') from exc
        finally:
            conn.close()

    def expect(self, status, allowed):
        if status not in allowed:
            raise DomainError(f'MinIO retornou HTTP {status}. Confira o bucket, a credencial e a permissão da operação.',
                              503, 'minio_response')

    def prepare_bucket(self, *, create=True, before_create=None):
        status, _ = self.request('HEAD')
        if status == 404 and create:
            if before_create is not None:
                before_create()
            status, _ = self.request('PUT')
            if status == 409:
                status, _ = self.request('HEAD')
        if status in {429, 500, 502, 503, 504}:
            raise DomainError(f'MinIO ainda não está pronto (HTTP {status}).', 503, 'minio_unavailable')
        self.expect(status, (200,))

    def read_or_copy(self, row):
        key = object_key(row)
        raw = row['content']
        status, data = self.request('GET', key, limit=len(raw))
        if status == 404:
            if hashlib.sha256(raw).hexdigest() != row['sha256']:
                raise DomainError('Cópia PostgreSQL com hash divergente.', 409, 'file_integrity')
            status, _ = self.request('PUT', key, raw, extra={'if-none-match':'*'})
            self.expect(status, (200, 412))
            status, data = self.request('GET', key, limit=len(raw))
        self.expect(status, (200,))
        if len(data) != len(raw) or hashlib.sha256(data).hexdigest() != row['sha256']:
            raise DomainError('Objeto MinIO com tamanho ou SHA-256 divergente.', 409, 'file_integrity')
        return data

    def remove(self, row):
        status, _ = self.request('DELETE', object_key(row))
        self.expect(status, (200, 204, 404))


def sync(db, store):
    from .postgres_backend import PostgresDatabase
    count = size = 0
    with PostgresDatabase(db.settings).read(snapshot=True) as conn:
        with conn.cursor(name='minio_files') as cursor:
            cursor.itersize = 1
            cursor.execute('''SELECT company_id,year,category,sha256,content FROM stored_files f
                WHERE NOT EXISTS (SELECT 1 FROM stored_file_tombstones t WHERE t.file_id=f.id) ORDER BY f.id''')
            for row in cursor:
                size += len(store.read_or_copy(row))
                count += 1
    return {'verified_objects': count, 'bytes': size}


def prepare_startup(db, store, *, create=True, attempts=16, pause=time.sleep):
    """Wait for the store and reconcile the selected database before serving requests."""
    identity = (db.settings.schema, store.endpoint.scheme, store.endpoint.hostname,
                store.endpoint.port or (443 if store.endpoint.scheme == 'https' else 80), store.bucket)
    marker = 'minio_sync_v1:' + hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    def invalidate():
        # Commit before creating the bucket so a restart after any interruption
        # cannot mistake the new bucket for a previously synchronized one.
        with db.transaction() as conn:
            conn.execute('DELETE FROM meta WHERE key=?', (marker,))

    for attempt in range(attempts):
        try:
            store.prepare_bucket(create=create, before_create=invalidate)
            break
        except DomainError as exc:
            if exc.code != 'minio_unavailable' or attempt + 1 == attempts:
                raise
            pause(2)
    else:
        raise ValueError('Número de tentativas de conexão precisa ser positivo.')
    # Serialize with app writers and commit only after successful readback.
    with db.transaction() as conn:
        if conn.execute('SELECT value FROM meta WHERE key=?', (marker,)).fetchone():
            return None
        report = sync(db, store)
        conn.execute('INSERT INTO meta(key,value) VALUES(?,?)', (marker, json.dumps(report)))
        return report


if __name__ == '__main__':
    from .postgres_operational import OperationalDatabase, settings_from_env
    parser = argparse.ArgumentParser(description='Transferir arquivos ativos do PostgreSQL e conferir a releitura no MinIO.')
    parser.add_argument('--create-bucket', action='store_true', help='Criar o bucket privado se ausente.')
    args = parser.parse_args()
    store = MinioFiles()
    if args.create_bucket:
        store.prepare_bucket()
    db = OperationalDatabase(settings_from_env(), os.environ.get('ESCRITURA_DATA_DIR','/data'), upgrade=False)
    print(json.dumps(sync(db, store)))
