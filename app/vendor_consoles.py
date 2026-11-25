"""Same-origin administrative routes for the upstream web consoles."""
import asyncio
from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
import logging
import os
import re
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .core import Core
from .object_store import configured

logger = logging.getLogger('uvicorn.error')
ROOT = '/ferramentas/'
COOKIE = 'escritura_session'
STYLES = b"""<style>
.escritura-return{position:fixed;bottom:1rem;right:1rem;z-index:2147483647;display:inline-flex;
align-items:center;min-height:2.25rem;padding:0 .85rem;border:1px solid #d0dce2;border-radius:.45rem;
background:#123b4e;color:white!important;font:600 14px system-ui,sans-serif;text-decoration:none!important;
box-shadow:0 2px 9px #1028382e}.escritura-return:focus-visible{outline:3px solid #478ea6;outline-offset:3px}
</style>"""
RETURN = b'<a class="escritura-return" href="/" aria-label="Voltar ao Escritura Integrada">&larr;&nbsp; Escritura Integrada</a>'
SAFE = {'GET', 'HEAD', 'OPTIONS'}
REQUEST_HEADERS = {'accept', 'accept-language', 'content-type', 'content-length', 'range',
                   'if-range', 'if-modified-since', 'if-none-match', 'origin', 'referer',
                   'x-csrf-token', 'x-pga-csrftoken', 'x-requested-with', 'user-agent'}
RESPONSE_HEADERS = {'content-type', 'content-disposition', 'content-encoding', 'content-length',
                    'content-range', 'accept-ranges', 'etag', 'last-modified', 'content-security-policy'}


@dataclass(frozen=True)
class Console:
    key: str
    port: int
    cookies: tuple[str, ...]

    @property
    def path(self):
        return ROOT + self.key

    @property
    def endpoint(self):
        return f'http://127.0.0.1:{self.port}'


PGADMIN = Console('pgadmin', 5050, ('escritura_pgadmin',))
OPENS3 = Console('opens3', 9090, ('token', 'idp-refresh-token'))


def links(db, demo, admin):
    if demo or not admin:
        return {}
    visible = {}
    if db.backend == 'sqlite':
        visible['sqlite'] = ROOT + 'sqlite/'
    elif db.backend == 'postgresql' and os.getenv('ESCRITURA_PGADMIN_ENABLED') == '1':
        visible['postgres'] = PGADMIN.path + '/'
    if configured(db) and os.getenv('ESCRITURA_OPENS3_ENABLED') == '1':
        visible['minio'] = OPENS3.path + '/'
    return visible


def navigation(html):
    html, head = re.subn(br'</head\s*>', STYLES + b'</head>', html, count=1, flags=re.I)
    if not head:
        return html
    return re.sub(br'<body\b[^>]*>', lambda match: match[0] + RETURN, html, count=1, flags=re.I)


def page_error(code, message):
    return HTMLResponse(
        f'<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>Ferramentas</title>'
        f'<body><h1>{message}</h1><a href="/">Voltar ao Escritura</a></body></html>',
        status_code=code, headers={'Cache-Control': 'no-store'},
    )


def request_origin(conn):
    if 'origin' in conn.headers:
        return conn.headers['origin']
    referer = conn.headers.get('referer')
    if referer:
        try:
            parts = urlsplit(referer)
        except ValueError:
            return 'null'
        return f'{parts.scheme}://{parts.netloc}'
    return None


def browser_origin(conn):
    parsed = urlsplit(str(conn.url))
    scheme = 'https' if parsed.scheme in {'https', 'wss'} else 'http'
    # A host proxy may terminate TLS outside the trusted ASGI proxy chain.
    # Browser Fetch Metadata independently confirms that the HTTPS source is
    # the same origin. Never derive the public scheme from forwarding headers.
    if (scheme == 'http' and conn.headers.get('sec-fetch-site') == 'same-origin'
            and request_origin(conn) == f'https://{parsed.netloc}'):
        scheme = 'https'
    return f'{scheme}://{parsed.netloc}'


def same_origin(conn):
    site = conn.headers.get('sec-fetch-site')
    if site in {'cross-site', 'same-site'}:
        return False
    supplied = request_origin(conn)
    return supplied == browser_origin(conn) if supplied is not None else site == 'same-origin'


def app_session(core, conn):
    token = conn.cookies.get(COOKIE)
    return Core.session(core, token) if token else {'authenticated': False}


def cookie_key(conn, console, name):
    digest = sha256(conn.cookies.get(COOKIE, '').encode()).hexdigest()[:24]
    return 'ei_' + console.key + '_' + digest + '_' + name


def forwarded_headers(conn, console, session):
    headers = {key: value for key, value in conn.headers.items() if key in REQUEST_HEADERS}
    cookies = SimpleCookie()
    for name in console.cookies:
        value = conn.cookies.get(cookie_key(conn, console, name))
        if value is not None:
            cookies[name] = value
    if cookies:
        headers['cookie'] = '; '.join(item.OutputString() for item in cookies.values())
    address = urlsplit(browser_origin(conn))
    headers['host'] = address.netloc
    headers['x-forwarded-host'] = address.netloc
    headers['x-forwarded-proto'] = address.scheme
    headers['x-forwarded-port'] = str(address.port or (443 if address.scheme == 'https' else 80))
    if console == PGADMIN:
        headers['x-script-name'] = console.path
        headers['x-scheme'] = address.scheme
        headers['x-escritura-user'] = f"usuario-{session['user']['id']}@admin.escritura.example.com"
        secret = os.environ.get('POSTGRES_PASSWORD', '')
        headers['x-pgadmin-webserver-secret'] = sha256(
            b'escritura-pgadmin-webserver-v1\0' + secret.encode()).hexdigest()
    return headers


def propagate_cookies(response, upstream, conn, console):
    for header in upstream.get_list('set-cookie'):
        jar = SimpleCookie()
        try:
            jar.load(header)
        except CookieError:
            continue
        for name, item in jar.items():
            if name not in console.cookies:
                continue
            cookie = SimpleCookie()
            alias = cookie_key(conn, console, name)
            cookie[alias] = item.value
            for attribute in ('expires', 'max-age'):
                cookie[alias][attribute] = item[attribute]
            cookie[alias]['path'] = console.path
            cookie[alias]['secure'] = browser_origin(conn).startswith('https://')
            cookie[alias]['httponly'] = True
            cookie[alias]['samesite'] = 'Strict'
            response.headers.append('set-cookie', cookie[alias].OutputString())


def upstream_url(console, conn):
    raw = conn.scope.get('raw_path', b'').decode('ascii')
    # The mount path is ASCII and fixed. Preserve the provider's escaped object
    # names when stripping it, and prevent an encoded traversal past the mount.
    if raw != console.path and not raw.startswith(console.path + '/'):
        return None
    path = raw[len(console.path):] or '/'
    if path.startswith('//') or any(part in {'.', '..'} for part in unquote(path).replace('\\', '/').split('/')):
        return None
    query = conn.scope['query_string'].decode('ascii')
    return console.endpoint + (raw if console == PGADMIN else path) + ('?' + query if query else '')


def route_redirect(location, conn, console):
    target = urlsplit(location)
    if target.netloc and target.netloc not in {urlsplit(browser_origin(conn)).netloc,
                                               urlsplit(console.endpoint).netloc}:
        return None
    if target.scheme and target.scheme not in {'http', 'https'}:
        return None
    if not target.path.startswith('/'):
        return location
    path = target.path
    if path != console.path and not path.startswith(console.path + '/'):
        path = console.path + '/' + path.lstrip('/')
    return urlunsplit(('', '', path, target.query, target.fragment))


async def enter_opens3(client, request, headers):
    from .minio_manager import MinioManager

    if request.method != 'GET' or request.url.path != OPENS3.path + '/' or not same_origin(request):
        return None
    if request.cookies.get(cookie_key(request, OPENS3, 'token')):
        return None
    manager = MinioManager.from_env()
    if manager is None:
        return None
    credentials = manager.credentials
    upstream = await client.post(OPENS3.endpoint + '/api/v1/login',
                                 headers={'host': headers['host']},
                                 json={'accessKey': credentials.access_key,
                                       'secretKey': credentials.secret_key.get_secret_value()}, timeout=8)
    if upstream.status_code == 204 and upstream.headers.get('set-cookie'):
        response = RedirectResponse(OPENS3.path + '/', status_code=303)
        propagate_cookies(response, upstream.headers, request, OPENS3)
        return response
    return None


async def forward(request, console, session):
    url = upstream_url(console, request)
    if url is None:
        return page_error(404, 'Caminho da ferramenta inválido.')
    headers = forwarded_headers(request, console, session)
    headers['accept-encoding'] = 'identity'
    client = httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=httpx.Timeout(300, connect=3))
    try:
        if console == OPENS3 and (entry := await enter_opens3(client, request, headers)):
            await client.aclose()
            return entry
        body = None
        if request.method in SAFE:
            headers.pop('content-length', None)
        elif headers.get('content-length') != '0':
            body = request.stream()
        outbound = client.build_request(request.method, url, headers=headers, content=body)
        upstream = await client.send(outbound, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        logger.warning('Console %s: falha no encaminhamento de %s (%s).',
                       console.key, request.method, type(exc).__name__)
        message = ('O pgAdmin 4 está iniciando ou indisponível. Confira o serviço pgadmin no Docker.'
                   if console == PGADMIN else 'O gerenciador está indisponível.')
        return page_error(503, message)
    except BaseException:
        await client.aclose()
        raise

    output = {key: value for key, value in upstream.headers.items() if key in RESPONSE_HEADERS}
    output['Cache-Control'] = 'no-store'
    location = upstream.headers.get('location')
    if location is not None:
        location = route_redirect(location, request, console)
        if location is None:
            await client.aclose()
            return page_error(502, 'Redirecionamento do gerenciador não autorizado.')
        output['Location'] = location

    content_type = upstream.headers.get('content-type', '').partition(';')[0]
    if console == OPENS3 and urlsplit(url).path.startswith('/api/') and (
        content_type in {'text/html', 'application/xhtml+xml', 'image/svg+xml'}
    ):
        # Objects are user content. Do not turn a download into an Escritura document.
        output['Content-Disposition'] = 'attachment'
        output['Content-Security-Policy'] = "sandbox; default-src 'none'"
    if request.method == 'GET' and content_type == 'text/html' and 'content-disposition' not in output:
        try:
            content = navigation(await upstream.aread())
        finally:
            await client.aclose()
        for key in ('content-length', 'content-encoding', 'etag'):
            output.pop(key, None)
        response = Response(content, upstream.status_code, headers=output)
    else:
        async def stream():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await client.aclose()
        response = StreamingResponse(stream(), upstream.status_code, headers=output)

    propagate_cookies(response, upstream.headers, request, console)
    return response


async def websocket_bridge(websocket, core, console, session):
    url = upstream_url(console, websocket)
    if url is None or not same_origin(websocket):
        await websocket.close(code=1008)
        return
    headers = forwarded_headers(websocket, console, session)
    public_host = headers.pop('host')
    origin = headers.pop('origin', None)
    parsed = urlsplit(url)
    address = urlunsplit(('ws', public_host, parsed.path, parsed.query, ''))
    try:
        async with connect(address, host='127.0.0.1', port=console.port,
                           additional_headers=headers, origin=origin,
                           subprotocols=websocket.scope.get('subprotocols') or None,
                           proxy=None, open_timeout=5, max_size=8 * 1024 * 1024) as upstream:
            await websocket.accept(subprotocol=upstream.subprotocol)

            async def to_upstream():
                while True:
                    packet = await websocket.receive()
                    if packet['type'] == 'websocket.disconnect':
                        return
                    await upstream.send(packet['text'] if packet.get('text') is not None else packet['bytes'])

            async def to_browser():
                async for payload in upstream:
                    if isinstance(payload, bytes):
                        await websocket.send_bytes(payload)
                    else:
                        await websocket.send_text(payload)

            async def monitor_session():
                while True:
                    await asyncio.sleep(20)
                    current = await run_in_threadpool(app_session, core, websocket)
                    if not current['authenticated'] or current['user']['role'] != 'admin':
                        return

            tasks = [asyncio.create_task(callback()) for callback in (to_upstream, to_browser, monitor_session)]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except (OSError, WebSocketException, TimeoutError, WebSocketDisconnect):
        pass
    with suppress(RuntimeError, WebSocketDisconnect):
        await websocket.close()


def register(application, core, db, demo):
    from . import vendor_sqlite

    vendor_sqlite.register(application, db)
    providers = {'pgadmin': PGADMIN, 'opens3': OPENS3}

    methods = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']

    @application.api_route(ROOT + '{provider}/{rest:path}', methods=methods)
    @application.api_route(ROOT + '{provider}', methods=methods)
    async def console_http(request: Request, provider: str):
        enabled = links(db, demo, True).values()
        if request.url.path == ROOT + 'sqlite' and ROOT + 'sqlite/' in enabled:
            return RedirectResponse(ROOT + 'sqlite/')
        console = providers.get(provider)
        if console is None or console.path + '/' not in enabled:
            return page_error(404, 'Ferramenta indisponível neste ambiente.')
        if console == PGADMIN and request.method in {'GET', 'HEAD'} and request.url.path.rstrip('/') == console.path:
            return RedirectResponse(console.path + '/browser/')
        session = request.state.console_session
        return await forward(request, console, session)

    @application.websocket(ROOT + '{provider}/{rest:path}')
    async def console_websocket(websocket: WebSocket, provider: str, rest: str):
        console = providers.get(provider)
        if console is None or console.path + '/' not in links(db, demo, True).values():
            await websocket.close(code=1008)
            return
        session = await run_in_threadpool(app_session, core, websocket)
        if not session['authenticated'] or session['user']['role'] != 'admin':
            await websocket.close(code=1008)
            return
        await websocket_bridge(websocket, core, console, session)
