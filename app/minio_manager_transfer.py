"""Portable ZIP transfers for current MinIO objects, with bounded staging."""
from pathlib import Path
import stat
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as CompressionError

from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .core import DomainError
from .minio_manager import MAX_UPLOAD, Object, validate_key

MAX_ARCHIVE = 512 * 1024 * 1024
MAX_ENTRIES = 2000
BLOCK_SIZE = 128 * 1024


def rejected():
    return DomainError('O ZIP deve ter até 2.000 entradas, 512 MiB no total e 24 MiB por objeto.',
                       413, 'minio_archive_limit')


def archive_key(key):
    if not key or key.startswith('/'):
        raise DomainError('O ZIP contém um caminho inválido.', 422, 'minio_archive_key')
    return validate_key(key)


def capture(manager, bucket, prefix, data_dir):
    workspace = tempfile.TemporaryDirectory(prefix='.minio-export-', dir=data_dir)
    try:
        output = Path(workspace.name) / 'bucket.zip'
        total = 0
        with ZipFile(output, 'x', compression=ZIP_DEFLATED, compresslevel=1) as archive:
            for count, item in enumerate(manager.archive_objects(bucket, prefix), 1):
                key = archive_key(item['key'])
                size = item['size']
                if size is None or size > MAX_UPLOAD or count > MAX_ENTRIES or total + size > MAX_ARCHIVE:
                    raise rejected()
                headers = {'if-match': '"' + item['etag'] + '"'} if item['etag'] else {}
                with manager.request('GET', bucket=bucket, key=key, extra=headers) as response:
                    with archive.open(key, 'w') as entry:
                        remaining = size
                        while chunk := response.read(min(remaining + 1, BLOCK_SIZE)):
                            remaining -= len(chunk)
                            if remaining < 0:
                                break
                            entry.write(chunk)
                        if remaining:
                            raise DomainError('Um objeto mudou durante a exportação. Gere o ZIP novamente.',
                                              409, 'minio_archive_changed')
                total += size
        if output.stat().st_size > MAX_ARCHIVE:
            raise rejected()
        return FileResponse(output, filename=bucket + '.zip', media_type='application/zip',
                            background=BackgroundTask(workspace.cleanup))
    except BaseException:
        workspace.cleanup()
        raise


def import_archive(manager, bucket, prefix, upload):
    if upload.size is not None and upload.size > MAX_ARCHIVE:
        raise rejected()
    target = prefix.rstrip('/') + '/' if prefix else ''
    try:
        with ZipFile(upload.file) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_ARCHIVE:
                raise rejected()
            keys = set()
            for entry in entries:
                key = archive_key(target + archive_key(entry.filename))
                if entry.file_size > MAX_UPLOAD:
                    raise rejected()
                if key in keys or stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1:
                    raise DomainError('O ZIP contém chaves duplicadas, links ou arquivos criptografados.',
                                      422, 'minio_archive_invalid')
                keys.add(key)
            if archive.testzip() is not None:
                raise BadZipFile('CRC')
            result = {'imported': 0, 'existing': 0}
            for entry in entries:
                key = target + entry.filename
                try:
                    manager.put(Object(bucket=bucket, key=key), archive.read(entry))
                except DomainError as error:
                    if error.code != 'minio_object_exists':
                        raise DomainError(f'A importação parou após gravar {result["imported"]} objeto(s). {error.detail}',
                                          error.status, error.code) from None
                    result['existing'] += 1
                else:
                    result['imported'] += 1
            return result
    except (BadZipFile, CompressionError, NotImplementedError, RuntimeError) as error:
        raise DomainError('O arquivo ZIP está inválido ou usa compactação sem suporte.',
                          422, 'minio_archive_invalid') from error
