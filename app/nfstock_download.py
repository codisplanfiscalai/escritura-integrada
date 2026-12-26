"""Download originals referenced by the authenticated NF-Stock API."""
from datetime import timezone
from email.utils import parsedate_to_datetime
import gzip
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from math import ceil
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit
from zipfile import BadZipFile, ZipFile
import zlib

from .core import DomainError
from .integrations import public_addresses

HOST = 'https://ms-exportacao-nfstock.pack.alterdata.com.br'
LIMIT = 24 * 1024 * 1024


def unpack_xml(raw):
    """Some storage responses wrap a single original. Bound the expanded bytes as well."""
    try:
        if raw.startswith(b'\x1f\x8b'):
            with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
                raw = stream.read(LIMIT+1)
        elif raw.startswith(b'PK\x03\x04'):
            with ZipFile(BytesIO(raw)) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if len(members)!=1 or not members[0].filename.lower().endswith('.xml') or members[0].file_size>LIMIT:
                    raise ValueError()
                with archive.open(members[0]) as stream:
                    raw = stream.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise ValueError()
        return raw
    except (BadZipFile, EOFError, OSError, RuntimeError, ValueError, zlib.error):
        raise DomainError('Arquivo de XML compactado inválido ou acima do limite.',502,'nfstock_invalid_xml') from None


def rate_limit(value):
    try:
        try:
            seconds = int(value)
        except (ValueError, TypeError):
            date = parsedate_to_datetime(value)
            seconds = ceil((date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()-time.time())
    except (ValueError, TypeError, OverflowError, AttributeError):
        seconds = 60
    error = DomainError('Limite de consultas do NF-Stock. Aguarde antes de retomar.', 429, 'nfstock_rate_limit')
    error.wait = max(1, min(seconds, 253402300799))
    return error


def download_xml(url, crm, target, token):
    """Resolve every redirect independently. Only the original API receives its bearer token."""
    if not isinstance(url, str) or not url:
        raise DomainError('Referência do XML ausente.', 502, 'nfstock_link')
    if url.startswith('/') and not url.startswith('//'):
        url = HOST + url
    try:
        for _ in range(4):
            if len(url) > 16384 or '\\' in url or any(ord(ch) < 33 for ch in url):
                raise ValueError()
            u = urlsplit(url)
            if (u.scheme != 'https' or not u.hostname or u.port not in (443, None)
                    or u.username is not None or u.password is not None or u.fragment):
                raise ValueError()
            address = public_addresses(u.hostname)[0]
            headers = {'Accept': 'application/xml, text/xml, application/octet-stream, */*'}
            if u.hostname == urlsplit(HOST).hostname and u.path.startswith(f'/api/v1/{crm}/{target}/'):
                headers['Authorization'] = f'Bearer {token}'
            conn = HTTPSConnection(u.hostname, timeout=15)
            try:
                with socket.create_connection((address, 443), timeout=15) as raw:
                    conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
                    conn.request('GET', (u.path or '/') + ('?' + u.query if u.query else ''), headers=headers)
                    response = conn.getresponse()
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.getheader('Location')
                        if not location:
                            raise ValueError()
                        url = urljoin(url, location)
                        continue
                    if response.status == 429:
                        raise rate_limit(response.getheader('Retry-After'))
                    if response.status in (401, 403, 404, 410):
                        raise DomainError('O link do XML expirou ou está indisponível.', 502, 'nfstock_link')
                    if 400 <= response.status < 500 and response.status != 408:
                        raise DomainError('O armazenamento recusou o link do arquivo XML.',502,'nfstock_link')
                    if response.status != 200:
                        raise DomainError('O NF-Stock não entregou o arquivo solicitado.', 502, 'nfstock_remote')
                    data = response.read(LIMIT + 1)
                    if len(data) > LIMIT:
                        raise DomainError('O XML excede o limite de recepção.', 502, 'nfstock_invalid_xml')
                    return data
            finally:
                conn.close()
        raise ValueError()
    except (ValueError, UnicodeError):
        raise DomainError('Endereço do XML recusado.', 502, 'nfstock_link') from None
    except (OSError, HTTPException):
        raise DomainError('Tempo de download do XML excedido ou serviço indisponível.', 504, 'nfstock_timeout') from None
