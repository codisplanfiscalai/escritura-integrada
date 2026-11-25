"""Administração S3 com credenciais do operador e endpoint fixo da instalação."""
from __future__ import annotations

from base64 import b64encode
from contextlib import contextmanager, suppress
from hashlib import md5, sha256
import http.client
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from urllib.parse import quote, unquote_plus, urlencode, urlsplit
from xml.etree import ElementTree

from fastapi import APIRouter, Form, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, SecretStr
from starlette.background import BackgroundTask

from .backup_providers import s3_headers
from .core import DomainError, audit
from . import tool_access

ROOT = '/api/minio-manager'
MAX_UPLOAD = 24 * 1024 * 1024
MAX_STREAM_UPLOAD = 512 * 1024 * 1024
MAX_XML = 2 * 1024 * 1024
PAGE_SIZE = 100
S3_XMLNS = 'http://s3.amazonaws.com/doc/2006-03-01/'


class Credentials(BaseModel):
    access_key: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_.@+=-]+$')
    secret_key: SecretStr = Field(min_length=1, max_length=1_024)


class Bucket(BaseModel):
    bucket: str = Field(min_length=3, max_length=63)


class BucketCompany(Bucket):
    company_id: int | None = Field(default=None, gt=0)


class Listing(Bucket):
    prefix: str = Field(default='', max_length=1024)
    cursor: str | None = Field(default=None, max_length=8192)


class Object(Bucket):
    key: str = Field(min_length=1, max_length=1024)
    version_id: str | None = Field(default=None, min_length=1, max_length=1024)


class Versions(Object):
    cursor: str | None = Field(default=None, max_length=1024)


class ObjectCopy(Object):
    target_bucket: str = Field(min_length=3, max_length=63)
    target_key: str = Field(min_length=1, max_length=1024)


class ObjectBatch(Bucket):
    keys: list[Annotated[str, Field(min_length=1, max_length=1024)]] = Field(min_length=1, max_length=100)
    confirmation: str = Field(max_length=63)


class BucketAction(Bucket):
    action: Literal['create', 'delete']
    confirmation: str | None = Field(default=None, max_length=63)


class ObjectDeletion(Object):
    confirmation: str = Field(max_length=1024)


class Directory(Bucket):
    prefix: str = Field(min_length=1, max_length=1024)


class Versioning(Bucket):
    status: Literal['Enabled', 'Suspended']


def validate_bucket(name):
    if (not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', name)
            or any(part in name for part in ('..', '.-', '-.'))
            or re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', name)):
        raise DomainError('Informe um nome de bucket S3 válido, com 3 a 63 caracteres.', 422, 'minio_bucket')
    return name


def validate_key(key):
    if (len(key.encode('utf-8')) > 1024 or '\\' in key
            or any(ord(char) < 32 or ord(char) == 127 for char in key)
            or {'.', '..'}.intersection(key.split('/'))):
        raise DomainError('Chave do objeto ou prefixo inválido.', 422, 'minio_key')
    return key


def parse_xml(data):
    try:
        source = data.decode('utf-8')
        lowered = source.lower()
        if '<!doctype' in lowered or '<!entity' in lowered:
            raise ValueError('XML declarations')
        root = ElementTree.fromstring(source)
        for element in root.iter():
            element.tag = element.tag.rsplit('}', 1)[-1]
        return root
    except (ValueError, ElementTree.ParseError):
        raise DomainError('O MinIO retornou uma resposta XML inválida.', 502, 'minio_xml') from None


def response_error(response):
    code = ''
    try:
        raw = response.read(16_385)
        if len(raw) < 16_385 and raw:
            code = parse_xml(raw).findtext('Code', '')
    except (OSError, http.client.HTTPException, DomainError):
        pass
    if response.status in (401, 403):
        return DomainError('Confira as chaves MinIO e as permissões para esta operação.', 403, 'minio_forbidden')
    if response.status == 404:
        return DomainError('Bucket, objeto ou versão não encontrado.', 404, 'minio_missing')
    if code == 'BucketNotEmpty':
        return DomainError('A exclusão exige um bucket vazio, incluindo versões e marcadores de exclusão.',
                           409, 'minio_bucket_not_empty')
    if response.status == 412:
        return DomainError('Já existe um objeto com esta chave. Escolha outra chave.', 409, 'minio_object_exists')
    if response.status == 409:
        return DomainError('O MinIO recusou a operação por conflito no bucket ou objeto.', 409, 'minio_conflict')
    if response.status in (400, 405, 411, 413):
        return DomainError('O MinIO recusou os parâmetros da operação.', 422, 'minio_bad_request')
    return DomainError('O MinIO não concluiu a operação. Confira a disponibilidade do serviço.', 502, 'minio_unavailable')


def integer_size(value):
    return int(value) if value and len(value) <= 20 and value.isascii() and value.isdigit() else None


class MinioManager:
    def __init__(self, endpoint, protected_bucket, credentials):
        self.endpoint = endpoint
        self.protected_bucket = protected_bucket
        self.credentials = credentials

    @classmethod
    def from_env(cls, *, operational=False):
        try:
            endpoint = urlsplit(os.getenv('ESCRITURA_MINIO_ENDPOINT', ''))
            port = endpoint.port
        except ValueError:
            return None
        if (endpoint.scheme not in ('http', 'https') or not endpoint.hostname or port == 0
                or endpoint.username is not None or endpoint.query or endpoint.fragment
                or endpoint.path not in ('', '/')):
            return None
        access_key = None if operational else os.getenv('ESCRITURA_MINIO_MANAGER_ACCESS_KEY')
        secret_key = None if operational else os.getenv('ESCRITURA_MINIO_MANAGER_SECRET_KEY')
        if not access_key and not secret_key:
            access_key, secret_key = (os.getenv('ESCRITURA_MINIO_ACCESS_KEY'),
                                      os.getenv('ESCRITURA_MINIO_SECRET_KEY'))
        if not access_key or not secret_key:
            return None
        try:
            credentials = Credentials(access_key=access_key, secret_key=secret_key)
        except ValueError:
            return None
        return cls(endpoint, os.getenv('ESCRITURA_MINIO_BUCKET', ''), credentials)

    def connect(self, method, *, bucket='', key='', query=None, body=b'', body_sha=None, extra=None, statuses=(200,)):
        uri = '/' + (validate_bucket(bucket) if bucket else '')
        if key:
            uri += '/' + quote(validate_key(key), safe='/-_.~')
        canonical = urlencode(sorted((query or {}).items()), quote_via=quote, safe='-_.~')
        target = uri + ('?' + canonical if canonical else '')
        secret = {'access_key_id': self.credentials.access_key,
                  'secret_access_key': self.credentials.secret_key.get_secret_value()}
        headers = s3_headers(method, uri, self.endpoint.netloc, 'us-east-1', secret, body_sha or sha256(body).hexdigest(),
                             extra or {}, canonical_query=canonical)
        connection_type = http.client.HTTPSConnection if self.endpoint.scheme == 'https' else http.client.HTTPConnection
        conn = connection_type(self.endpoint.hostname, self.endpoint.port, timeout=30)
        try:
            conn.request(method, target, body=body, headers=headers)
            reply = conn.getresponse()
            if reply.status not in statuses:
                raise response_error(reply)
            return conn, reply
        except DomainError:
            conn.close()
            raise
        except (OSError, http.client.HTTPException):
            conn.close()
            raise DomainError('MinIO indisponível. Confira o serviço e a rede.', 503, 'minio_unavailable') from None

    @contextmanager
    def request(self, method, **kwargs):
        conn, reply = self.connect(method, **kwargs)
        try:
            yield reply
        except (OSError, http.client.HTTPException):
            raise DomainError('Não foi possível ler a resposta do MinIO.', 502, 'minio_unavailable') from None
        finally:
            conn.close()

    def xml(self, **kwargs):
        with self.request('GET', **kwargs) as reply:
            data = reply.read(MAX_XML + 1)
        if len(data) > MAX_XML:
            raise DomainError('A resposta do catálogo MinIO excedeu o limite.', 502, 'minio_xml')
        return parse_xml(data)

    def buckets(self):
        try:
            root = self.xml()
        except DomainError as exc:
            if exc.code != 'minio_forbidden' or not self.protected_bucket:
                raise
            # A service key may be authorized only on the operational bucket.
            with self.request('HEAD', bucket=self.protected_bucket):
                return {'buckets': [{'name': self.protected_bucket, 'created_at': None, 'operational': True}]}
        return {'buckets': [{'name': item.findtext('Name', ''), 'created_at': item.findtext('CreationDate'),
                             'operational': item.findtext('Name') == self.protected_bucket}
                            for item in root.findall('./Buckets/Bucket') if item.findtext('Name')]}

    def objects(self, target):
        query = {'list-type': '2', 'max-keys': str(PAGE_SIZE), 'prefix': validate_key(target.prefix),
                 'delimiter': '/', 'encoding-type': 'url'}
        if target.cursor:
            query['continuation-token'] = target.cursor
        root = self.xml(bucket=target.bucket, query=query)
        folders = [unquote_plus(item.findtext('Prefix', '')) for item in root.findall('CommonPrefixes')]
        objects = [{'key': unquote_plus(item.findtext('Key', '')), 'size': integer_size(item.findtext('Size')),
                    'modified_at': item.findtext('LastModified'), 'etag': item.findtext('ETag', '').strip('"')}
                   for item in root.findall('Contents')]
        return {'folders': folders, 'objects': objects, 'next_cursor': root.findtext('NextContinuationToken')}

    def archive_objects(self, bucket, prefix):
        query = {'list-type': '2', 'max-keys': str(PAGE_SIZE), 'prefix': validate_key(prefix), 'encoding-type': 'url'}
        while True:
            root = self.xml(bucket=bucket, query=query)
            for item in root.findall('Contents'):
                yield {'key': unquote_plus(item.findtext('Key', '')), 'size': integer_size(item.findtext('Size')),
                       'etag': item.findtext('ETag', '').strip('"')}
            cursor = root.findtext('NextContinuationToken')
            if not cursor or cursor == query.get('continuation-token'):
                break
            query['continuation-token'] = cursor

    def version_list(self, target):
        query = {'versions': '', 'max-keys': str(PAGE_SIZE), 'encoding-type': 'url', 'prefix': validate_key(target.key)}
        if target.cursor:
            query.update({'key-marker': target.key, 'version-id-marker': target.cursor})
        root = self.xml(bucket=target.bucket, query=query)
        versions = [{'version_id': item.findtext('VersionId'), 'latest': item.findtext('IsLatest') == 'true',
                     'deleted': item.tag == 'DeleteMarker', 'size': integer_size(item.findtext('Size')),
                     'modified_at': item.findtext('LastModified')}
                    for item in root if item.tag in ('Version', 'DeleteMarker')
                    and unquote_plus(item.findtext('Key', '')) == target.key]
        marker = root.findtext('NextVersionIdMarker') if unquote_plus(root.findtext('NextKeyMarker', '')) == target.key else None
        return {'versions': versions, 'next_cursor': marker}

    def object_args(self, target):
        return {'bucket': target.bucket, 'key': target.key,
                'query': {'versionId': target.version_id} if target.version_id is not None else {}}

    def metadata(self, target):
        with self.request('HEAD', **self.object_args(target)) as reply:
            return {'type': reply.getheader('Content-Type'), 'size': integer_size(reply.getheader('Content-Length')),
                    'etag': (reply.getheader('ETag') or '').strip('"'), 'modified_at': reply.getheader('Last-Modified'),
                    'version_id': reply.getheader('x-amz-version-id')}

    def download(self, target):
        conn, reply = self.connect('GET', **self.object_args(target))
        filename = target.key.rstrip('/').rsplit('/', 1)[-1] or 'objeto'
        headers = {'Content-Disposition': "attachment; filename*=UTF-8''" + quote(filename, safe='')}
        length = integer_size(reply.getheader('Content-Length'))
        if length is not None:
            headers['Content-Length'] = str(length)

        def chunks():
            try:
                while chunk := reply.read(128 * 1024):
                    yield chunk
            finally:
                conn.close()

        return StreamingResponse(chunks(), headers=headers, media_type='application/octet-stream',
                                 background=BackgroundTask(conn.close))

    def bucket_action(self, target):
        method, status = ('PUT', 200) if target.action == 'create' else ('DELETE', 204)
        with self.request(method, bucket=target.bucket, statuses=(status,)):
            return {'bucket': target.bucket}

    def put(self, target, data):
        with self.request('PUT', bucket=target.bucket, key=target.key, body=data,
                          extra={'if-none-match': '*', 'content-type': 'application/octet-stream'}) as reply:
            return {'key': target.key, 'etag': (reply.getheader('ETag') or '').strip('"')}

    def put_stream(self, target, path, size, digest):
        headers = {'if-none-match': '*', 'content-type': 'application/octet-stream', 'content-length': str(size)}
        with path.open('rb') as body, self.request('PUT', bucket=target.bucket, key=target.key, body=body,
                                                  extra=headers, body_sha=digest) as reply:
            return {'key': target.key, 'size': size, 'etag': (reply.getheader('ETag') or '').strip('"')}

    def copy_object(self, target):
        destination = Object(bucket=validate_bucket(target.target_bucket), key=validate_key(target.target_key))
        with self.request('GET', **self.object_args(target)) as reply:
            size = integer_size(reply.getheader('Content-Length'))
            if size is not None and size > MAX_UPLOAD:
                raise DomainError('A cópia pelo gerenciador aceita objetos de até 24 MiB.', 413, 'minio_upload_limit')
            data = reply.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise DomainError('A cópia pelo gerenciador aceita objetos de até 24 MiB.', 413, 'minio_upload_limit')
        if size is not None and len(data) != size:
            raise DomainError('O MinIO retornou uma cópia incompleta.', 502, 'minio_unavailable')
        return self.put(destination, data)

    def delete(self, target):
        with self.request('DELETE', statuses=(204,), **self.object_args(target)):
            return {'key': target.key}

    def delete_many(self, target):
        keys = list(dict.fromkeys(map(validate_key, target.keys)))
        request = ElementTree.Element('Delete', {'xmlns': S3_XMLNS})
        for key in keys:
            ElementTree.SubElement(ElementTree.SubElement(request, 'Object'), 'Key').text = key
        body = ElementTree.tostring(request, encoding='utf-8')
        headers = {'content-type': 'application/xml',
                   'content-md5': b64encode(md5(body, usedforsecurity=False).digest()).decode('ascii')}
        with self.request('POST', bucket=target.bucket, query={'delete': ''}, body=body, extra=headers) as reply:
            raw = reply.read(MAX_XML + 1)
        if len(raw) > MAX_XML:
            raise DomainError('O resultado da exclusão em lote excedeu o limite.', 502, 'minio_xml')
        result = parse_xml(raw)
        deleted = [item.findtext('Key') for item in result.findall('Deleted')]
        errors = [{'key': item.findtext('Key'), 'code': item.findtext('Code')} for item in result.findall('Error')]
        if set(deleted).union(item['key'] for item in errors) != set(keys):
            raise DomainError('Confira os objetos do bucket após uma resposta incompleta do MinIO.', 502, 'minio_xml')
        return {'deleted': deleted, 'errors': errors}

    def version_status(self, target):
        root = self.xml(bucket=target.bucket, query={'versioning': ''})
        return {'status': root.findtext('Status') or 'Disabled'}

    def set_versioning(self, target):
        body = (f'<VersioningConfiguration xmlns="{S3_XMLNS}"><Status>{target.status}</Status>'
                '</VersioningConfiguration>').encode()
        extra = {'content-type': 'application/xml',
                 'content-md5': b64encode(md5(body, usedforsecurity=False).digest()).decode('ascii')}
        with self.request('PUT', bucket=target.bucket, query={'versioning': ''}, body=body, extra=extra):
            return {'status': target.status}


def register(app, db):
    from . import minio_manager_transfer as transfer

    router = APIRouter(prefix=ROOT)
    manager = MinioManager.from_env() if not app.state.demo else None

    def operator(request, payload=None, *, available=True, admin=False):
        user = request.state.session['user']
        with db.read() as conn:
            access = tool_access.authorize(conn, user['id'], 'minio', admin=admin)
        if available and manager is None:
            raise DomainError('Configure o endpoint e as chaves MinIO no servidor.',
                              409, 'minio_manager_unavailable')
        if payload is not None:
            tool_access.require_resource(access, payload.bucket, manager.protected_bucket)
        return user, access

    def mutate(user, action, target, execute, *, key=None):
        validate_bucket(target.bucket)
        details = {'operation': action, 'bucket': target.bucket}
        if key is not None:
            details['key_sha256'] = sha256(validate_key(key).encode()).hexdigest()
        def record(state, **info):
            with db.transaction() as conn:
                audit(conn, None, user['username'], state, 'minio_manager', target.bucket, details | info)
        record('solicitado')
        try:
            result = execute()
        except DomainError as exc:
            with suppress(Exception):
                record('falhou', error=exc.code)
            raise
        with suppress(Exception):
            record('concluído')
        return result

    @router.get('')
    def status(request: Request):
        _, access = operator(request, available=False)
        return {'available': manager is not None, 'upload_limit': MAX_UPLOAD, 'stream_upload_limit': MAX_STREAM_UPLOAD,
                'archive_limit': transfer.MAX_ARCHIVE, 'admin': access['admin']}

    @router.post('/buckets')
    def buckets(request: Request):
        _, access = operator(request)
        allowed = access['resources']
        with db.read() as conn:
            bindings = tool_access.resource_bindings(conn, 'minio') if access['admin'] else {}
        return {'buckets': [item | {'company_id': bindings.get(item['name'])}
                            for item in manager.buckets()['buckets'] if allowed is None
                            or item['name'] in allowed and item['name'] != manager.protected_bucket]}

    @router.put('/company')
    def bind_company(request: Request, payload: BucketCompany):
        user, _ = operator(request, admin=True)
        if payload.bucket == manager.protected_bucket:
            raise DomainError('Selecione um bucket dedicado à empresa.', 422, 'minio_shared_bucket')
        with manager.request('HEAD', bucket=payload.bucket):
            pass
        with db.transaction() as conn:
            tool_access.assign_resource(conn, user, 'minio', payload.bucket, payload.company_id)
        return {'company_id': payload.company_id}

    @router.post('/objects')
    def objects(request: Request, payload: Listing):
        operator(request, payload)
        return manager.objects(payload)

    @router.post('/metadata')
    def metadata(request: Request, payload: Object):
        operator(request, payload)
        return manager.metadata(payload)

    @router.post('/download')
    def download(request: Request, payload: Object):
        operator(request, payload)
        return manager.download(payload)

    @router.post('/versions')
    def versions(request: Request, payload: Versions):
        operator(request, payload)
        return manager.version_list(payload)

    @router.post('/versioning')
    def versioning(request: Request, payload: Bucket):
        operator(request, payload)
        return manager.version_status(payload)

    @router.post('/versioning-action')
    def versioning_action(request: Request, payload: Versioning):
        user, _ = operator(request, admin=True)
        return mutate(user, 'versioning_' + payload.status, payload, lambda: manager.set_versioning(payload))

    @router.post('/bucket-action')
    def change_bucket(request: Request, payload: BucketAction):
        user, _ = operator(request, admin=True)
        if payload.action == 'delete' and payload.confirmation != payload.bucket:
            raise DomainError('Digite o nome do bucket para confirmar a exclusão.', 422, 'minio_confirmation')
        def run():
            result = manager.bucket_action(payload)
            with db.transaction() as conn:
                tool_access.forget_resource(conn, 'minio', payload.bucket)
            return result

        return mutate(user, 'bucket_' + payload.action, payload, run)

    @router.post('/delete-object')
    def delete_object(request: Request, payload: ObjectDeletion):
        user, _ = operator(request, admin=True)
        if payload.confirmation != payload.key:
            raise DomainError('Digite a chave do objeto para confirmar a exclusão.', 422, 'minio_confirmation')
        action = 'version_delete' if payload.version_id is not None else 'object_delete'
        return mutate(user, action, payload, lambda: manager.delete(payload), key=payload.key)

    @router.post('/copy-object')
    def copy_object(request: Request, payload: ObjectCopy):
        user, _ = operator(request, payload, admin=True)
        target = Object(bucket=payload.target_bucket, key=payload.target_key)
        return mutate(user, 'object_copy', target, lambda: manager.copy_object(payload), key=target.key)

    @router.post('/delete-objects')
    def delete_objects(request: Request, payload: ObjectBatch):
        user, _ = operator(request, payload, admin=True)
        if payload.confirmation != payload.bucket:
            raise DomainError('Digite o nome do bucket para confirmar a exclusão.', 422, 'minio_confirmation')
        return mutate(user, 'objects_delete_batch', payload, lambda: manager.delete_many(payload))

    @router.post('/folder')
    def create_folder(request: Request, payload: Directory):
        user, _ = operator(request, admin=True)
        key = validate_key(payload.prefix.rstrip('/') + '/')
        target = Object(**payload.model_dump(), key=key)
        return mutate(user, 'folder_create', target, lambda: manager.put(target, b''), key=target.key)

    @router.post('/upload')
    def upload(request: Request, file: UploadFile,
               bucket: Annotated[str, Form(min_length=3, max_length=63)],
               key: Annotated[str, Form(min_length=1, max_length=1024)]):
        user, _ = operator(request, admin=True)
        target = Object(bucket=bucket, key=key)
        validate_bucket(bucket)
        if file.size is not None and file.size > MAX_UPLOAD:
            raise DomainError('O upload pelo gerenciador aceita arquivos de até 24 MiB.', 413, 'minio_upload_limit')
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise DomainError('O upload pelo gerenciador aceita arquivos de até 24 MiB.', 413, 'minio_upload_limit')
        return mutate(user, 'object_upload', target, lambda: manager.put(target, data), key=key)

    @router.post('/upload-stream')
    async def upload_stream(request: Request, bucket: Annotated[str, Query(min_length=3, max_length=63)],
                            key: Annotated[str, Query(min_length=1, max_length=1024)]):
        target = Object(bucket=validate_bucket(bucket), key=validate_key(key))
        user, _ = await run_in_threadpool(operator, request, target, admin=True)
        limit_message = 'Cada arquivo pode ter até 512 MiB.'
        declared = integer_size(request.headers.get('Content-Length'))
        if declared is not None and declared > MAX_STREAM_UPLOAD:
            raise DomainError(limit_message, 413, 'minio_upload_limit')
        digest, size = sha256(), 0
        try:
            with TemporaryDirectory(prefix='.minio-upload-', dir=db.data_dir) as work:
                path = Path(work) / 'object'
                with path.open('xb') as output:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_STREAM_UPLOAD:
                            raise DomainError(limit_message, 413, 'minio_upload_limit')
                        digest.update(chunk)
                        await run_in_threadpool(output.write, chunk)
                if declared is not None and size != declared:
                    raise DomainError('O upload recebido está incompleto.', 400, 'minio_upload_incomplete')
                return await run_in_threadpool(mutate, user, 'object_upload', target,
                                               lambda: manager.put_stream(target, path, size, digest.hexdigest()), key=key)
        except OSError as error:
            raise DomainError('O armazenamento local não conseguiu preparar o upload.', 507, 'minio_upload_storage') from error

    @router.get('/backup')
    def backup(request: Request, bucket: Annotated[str, Query(min_length=3, max_length=63)],
               prefix: Annotated[str, Query(max_length=1024)] = ''):
        target = Bucket(bucket=bucket)
        user, _ = operator(request, target, admin=True)
        return mutate(user, 'bucket_export', target, lambda: transfer.capture(manager, bucket, prefix, db.data_dir))

    @router.post('/restore')
    def restore(request: Request, file: UploadFile,
                bucket: Annotated[str, Form(min_length=3, max_length=63)],
                prefix: Annotated[str, Form(max_length=1024)] = ''):
        target = Bucket(bucket=bucket)
        user, _ = operator(request, admin=True)
        return mutate(user, 'bucket_import', target, lambda: transfer.import_archive(manager, bucket, prefix, file))

    @router.get('/history')
    def history(request: Request):
        operator(request, admin=True)
        with db.read() as conn:
            entries = conn.execute("""
                SELECT id,actor,action,entity_id AS bucket,details_json,created_at
                FROM audit WHERE entity='minio_manager' ORDER BY id DESC LIMIT 100
            """)
            return {'items': [{key: value for key, value in dict(row).items() if key != 'details_json'}
                              | {'details': json.loads(row['details_json'])} for row in entries]}

    app.include_router(router)
