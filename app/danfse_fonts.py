"""Provision the original NT 008 font programs from the customer's Perfex ZIP."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from zipfile import BadZipFile, ZipFile
import zlib

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from .core import DomainError

MAX_UPLOAD = 20 * 1024 * 1024
MAX_FONT = 2 * 1024 * 1024
SOURCE = 'nfse_nacional/vendor/pdf-runtime/fonts/nt008/'
# Hashes of the original TrueType programs from the Perfex 1.1.3 reference.
PROGRAMS = {
    'arial': ('DANFSeArial', '413c78f91bd39e134f3c0bb204b1d5a90f29df9efddc8fd26950a178058d5d74'),
    'arialb': ('DANFSeArialBold', 'df70597f0bdf49da3af270138f8a34396e4f5618c671a1db3480e626f38aaece'),
    'microsoftsansserif': ('DANFSeMicrosoftSansSerif', '8e379d710ae7c475bcaf81dc5ca68e06c45dc88bbc7b4c00eeac5296e6a89970'),
}
FONT_NAMES = tuple(name for name, _ in PROGRAMS.values())
_LOCK = Lock()


def _verified_programs(package):
    with ZipFile(package) as archive:
        members = archive.infolist()
        for key, (_, digest) in PROGRAMS.items():
            member = SOURCE + key + '.z'
            entries = [entry for entry in members if entry.filename == member]
            if len(entries) != 1 or not 0 < entries[0].file_size <= MAX_FONT:
                raise ValueError('Entrada de fonte ausente ou inválida.')
            compressed = archive.read(entries[0])
            decoder = zlib.decompressobj()
            original = decoder.decompress(compressed, MAX_FONT)
            if not decoder.eof or decoder.unused_data or sha256(original).hexdigest() != digest:
                raise ValueError('Fonte diferente da versão de referência.')
            yield key, compressed, original


def install(data_dir, incoming):
    try:
        programs = list(_verified_programs(incoming))
    except (BadZipFile, ValueError, zlib.error, OSError, RuntimeError, NotImplementedError):
        raise DomainError('Pacote inválido. Selecione o ZIP original do módulo NFS-e Nacional Perfex 1.1.3 com as três fontes DANFSe.', 422, 'invalid_danfse_fonts') from None

    destination = Path(data_dir) / 'danfse-fonts.zip'
    with NamedTemporaryFile(dir=destination.parent, prefix='.danfse-fonts-', delete=False) as temp:
        pending = Path(temp.name)
        try:
            with temp, ZipFile(temp, 'w') as archive:
                for key, compressed, _ in programs:
                    archive.writestr(SOURCE + key + '.z', compressed)
            os.replace(pending, destination)
        finally:
            pending.unlink(missing_ok=True)


def registered_fonts(data_dir):
    """Return ReportLab fonts only when this installation has provisioned them."""
    if data_dir is None:
        return None
    source = Path(data_dir) / 'danfse-fonts.zip'
    if not source.is_file():
        return None

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    with _LOCK:
        if not set(FONT_NAMES) <= set(pdfmetrics.getRegisteredFontNames()):
            try:
                programs = list(_verified_programs(source))
            except (BadZipFile, ValueError, zlib.error, OSError, RuntimeError, NotImplementedError):
                raise DomainError('As fontes DANFSe instaladas estão indisponíveis.', 503, 'danfse_fonts_unavailable') from None
            for key, _, original in programs:
                pdfmetrics.registerFont(TTFont(PROGRAMS[key][0], BytesIO(original)))
    return FONT_NAMES


def register(app, core):
    @app.post('/api/danfse-fonts')
    async def upload(request: Request):
        data = BytesIO()
        async for part in request.stream():
            if data.tell() + len(part) > MAX_UPLOAD:
                raise DomainError('O pacote de fontes excede 20 MiB.', 413, 'request_too_large')
            data.write(part)
        data.seek(0)
        await run_in_threadpool(install, core.db.data_dir, data)
        return {'installed': True}
