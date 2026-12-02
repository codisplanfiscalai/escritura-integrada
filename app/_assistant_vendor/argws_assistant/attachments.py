"""Bounded attachment validation. Extracted content is data, never an instruction."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import io
from pathlib import PurePosixPath
import stat
import zipfile

from .contracts import Fault

MAX_FILES = 100
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_BATCH_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 150 * 1024 * 1024


@dataclass(frozen=True)
class Item:
    name: str
    content: bytes
    kind: str
    sha256: str


def inspect(name: str, content: bytes) -> Item:
    name = str(name).replace('\\', '/')
    if (not name or len(name) > 240 or PurePosixPath(name).name != name
            or any(ord(c) < 32 for c in name) or ':' in name or '\x00' in name):
        raise Fault('attachment_name', 'Nome de arquivo inválido.', 422)
    if not content or len(content) > MAX_FILE_BYTES:
        raise Fault('attachment_size', 'Arquivo vazio ou acima de 25 MiB.', 413)
    extension = PurePosixPath(name).suffix.lower()
    leading = content.lstrip(b'\xef\xbb\xbf\x00 \r\n\t')
    kind = None
    if extension == '.xml' and leading.startswith(b'<'):
        if b'<!DOCTYPE' in content.upper() or b'<!ENTITY' in content.upper():
            raise Fault('active_content', 'XML com declaração de entidade não é aceito.', 422)
        kind = 'xml'
    elif extension == '.pdf' and content.startswith(b'%PDF-'):
        kind = 'pdf'
    elif extension == '.png' and content.startswith(b'\x89PNG\r\n\x1a\n'):
        kind = 'png'
    elif extension in {'.jpg', '.jpeg'} and content.startswith(b'\xff\xd8\xff'):
        kind = 'jpeg'
    elif extension == '.webp' and content.startswith(b'RIFF') and content[8:12] == b'WEBP':
        kind = 'webp'
    elif extension == '.zip' and zipfile.is_zipfile(io.BytesIO(content)):
        kind = 'zip'
    if kind is None:
        raise Fault('attachment_type', 'Conteúdo incompatível. Use XML, ZIP, PDF, PNG, JPEG ou WebP.', 422)
    return Item(name, content, kind, hashlib.sha256(content).hexdigest())


def unpack(files: list[tuple[str, bytes]]) -> tuple[list[Item], list[dict]]:
    if not 1 <= len(files) <= MAX_FILES or sum(len(data) for _, data in files) > MAX_BATCH_BYTES:
        raise Fault('attachment_batch', 'Lote acima de 100 arquivos ou 100 MiB.', 413)
    items, errors, expanded, count = [], [], 0, 0
    for name, content in files:
        try:
            item = inspect(name, content)
            if item.kind != 'zip':
                count += 1
                expanded += len(content)
                if count > MAX_FILES or expanded > MAX_EXPANDED_BYTES:
                    raise Fault('zip_expansion', 'Expansão do lote acima do limite.', 413)
                items.append(item)
                continue
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries) + count > MAX_FILES:
                    raise Fault('zip_count', 'ZIP acima do limite de itens.', 413)
                for info in entries:
                    if info.is_dir():
                        continue
                    count += 1
                    mode = info.external_attr >> 16
                    path = PurePosixPath(info.filename.replace('\\', '/'))
                    if (info.flag_bits & 1 or stat.S_ISLNK(mode) or path.is_absolute()
                            or '..' in path.parts or ':' in str(path) or len(path.parts) > 8
                            or info.file_size > MAX_FILE_BYTES
                            or info.file_size > max(1024 * 1024, info.compress_size * 100)
                            or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
                        raise Fault('zip_entry', 'ZIP contém item protegido, caminho inválido ou expansão excessiva.', 422)
                    expanded += info.file_size
                    if expanded > MAX_EXPANDED_BYTES:
                        raise Fault('zip_expansion', 'Expansão do lote acima de 150 MiB.', 413)
                    with archive.open(info) as stream:
                        raw = stream.read(MAX_FILE_BYTES + 1)
                    try:
                        member = inspect(path.name, raw)
                        if member.kind == 'zip':
                            raise Fault('nested_archive', 'Arquivos compactados dentro de ZIP não são processados.', 422)
                        items.append(member)
                    except Fault as error:
                        errors.append({'name': path.name[:240], 'status': 'invalid', 'code': error.code, 'reason': error.detail})
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            errors.append({'name': str(name)[:240], 'status': 'invalid', 'code': 'zip_integrity', 'reason': 'ZIP inválido ou corrompido.'})
        except Fault as error:
            errors.append({'name': str(name)[:240], 'status': 'invalid', 'code': error.code, 'reason': error.detail})
    return items, errors
