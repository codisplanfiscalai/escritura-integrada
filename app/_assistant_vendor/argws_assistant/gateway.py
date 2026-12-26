"""Private OCI service: provider transport/configuration, no host database access."""
from __future__ import annotations
import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool

from . import __version__
from .ai import AI
from .contracts import Fault, canonical
from .store import Store

PROTOCOL = '1.0'
KEY_PATH = Path('/run/assistant/transport.key')


def signature(secret, method, path, stamp, nonce, application, installation, body):
    value = '\n'.join([method, path, stamp, nonce, application, installation, hashlib.sha256(body).hexdigest()])
    return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()


def create_app(root='/state/ai', key_path=KEY_PATH, transport=None):
    store = Store(root, 'assistant-core')
    key_path = Path(key_path)
    key_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        with key_path.open('xb') as output:
            os.chmod(key_path, 0o600)
            output.write(secrets.token_bytes(32))
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError:
        pass
    if len(key_path.read_bytes()) != 32:
        raise RuntimeError('Invalid installation transport key')
    with store.transaction() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS ai_nonces(nonce TEXT PRIMARY KEY,expires REAL NOT NULL)')
    ai = AI(store, transport)
    app = FastAPI(title='Assistant Core · IA', version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.ai = ai

    @app.exception_handler(Fault)
    async def fault(_request, error):
        return JSONResponse({'code': error.code, 'detail': error.detail}, status_code=error.status,
                            headers={'Cache-Control': 'no-store'})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({'code': 'invalid_request', 'detail': 'Requisição inválida.'}, status_code=422)

    @app.middleware('http')
    async def private_transport(request, call_next):
        if request.url.path == '/health/live' and request.method == 'GET':
            return await call_next(request)
        try:
            if request.url.query or not request.url.path.startswith('/internal/'):
                raise Fault('unauthenticated', 'Rota privada.', 401)
            content = bytearray()
            async for chunk in request.stream():
                content.extend(chunk)
                if len(content) > 11_000_000:
                    raise Fault('request_size', 'Requisição acima do limite.', 413)
            request._body = bytes(content)
            headers = request.headers
            stamp, nonce = headers.get('x-core-time', ''), headers.get('x-core-nonce', '')
            product, installation = headers.get('x-core-application', ''), headers.get('x-core-installation', '')
            if (not stamp.isdigit() or abs(time.time()-int(stamp)) > 60 or not re.fullmatch(r'[a-f0-9]{32}', nonce)
                or not re.fullmatch(r'[a-z][a-z0-9_-]{1,63}', product)
                or not re.fullmatch(r'[a-f0-9-]{36}', installation)):
                raise Fault('unauthenticated', 'Autenticação privada inválida.', 401)
            expected = signature(key_path.read_bytes(), request.method, request.url.path, stamp, nonce,
                                 product, installation, bytes(content))
            if not hmac.compare_digest(expected, headers.get('x-core-signature', '')):
                raise Fault('unauthenticated', 'Autenticação privada inválida.', 401)
            with store.transaction() as conn:
                binding = product+':'+installation
                conn.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('host_binding',?)", (binding,))
                registered = conn.execute("SELECT value FROM metadata WHERE key='host_binding'").fetchone()[0]
                if registered != binding:
                    raise Fault('installation_mismatch', 'O Core pertence a outra instalação.', 403)
                conn.execute('DELETE FROM ai_nonces WHERE expires<?', (time.time(),))
                if conn.execute('SELECT 1 FROM ai_nonces WHERE nonce=?', (nonce,)).fetchone():
                    raise Fault('replay', 'Requisição já recebida.', 401)
                if conn.execute('SELECT count(*) FROM ai_nonces').fetchone()[0] >= 2000:
                    raise Fault('rate_limit', 'Limite de requisições da instalação.', 429)
                conn.execute('INSERT INTO ai_nonces VALUES(?,?)', (nonce, time.time()+120))
        except Fault as error:
            return await fault(request, error)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/health/live')
    def health():
        return {'status': 'ok', 'core_version': __version__, 'protocol': PROTOCOL}

    @app.get('/internal/ai/settings')
    def settings():
        return ai.settings() | {'distribution': 'oci', 'core_version': __version__}

    @app.put('/internal/ai/settings')
    def configure(data: dict):
        return ai.configure(data) | {'distribution': 'oci', 'core_version': __version__}

    @app.post('/internal/ai/turn')
    def turn(data: dict):
        if set(data) != {'instructions', 'messages', 'tools', 'revision', 'share_data'}:
            raise Fault('invalid_request', 'Contrato de inferência inválido.', 422)
        return ai.turn(**data)

    @app.post('/internal/ai/models')
    def models(data: dict):
        return ai.models(data)

    @app.post('/internal/ai/stream')
    def stream(data: dict):
        if set(data) != {'instructions', 'messages', 'tools', 'revision', 'share_data'}:
            raise Fault('invalid_request', 'Contrato de inferência inválido.', 422)
        # Validate before opening the response; provider secrets stay in this process.
        ai._payload(**data)
        def events():
            try:
                for event in ai.stream(**data):
                    yield canonical(event)+'\n'
            except Fault as error:
                yield canonical({'type': 'error', 'code': error.code, 'detail': error.detail,
                                 'status': error.status})+'\n'
            except Exception:
                yield canonical({'type': 'error', 'code': 'provider_unavailable',
                                 'detail': 'A resposta foi interrompida.', 'status': 502})+'\n'
        return StreamingResponse(events(), media_type='application/x-ndjson',
                                 headers={'X-Accel-Buffering': 'no'})

    @app.post('/internal/ai/transcribe')
    def transcribe(data: dict):
        try:
            raw = base64.b64decode(data['audio'], validate=True)
            return ai.transcribe(raw, data['mime'], confirmed=data.get('confirmed'), revision=data.get('revision'))
        except (ValueError, KeyError, TypeError):
            raise Fault('invalid_audio', 'Gravação inválida.', 422) from None

    @app.get('/internal/assets/{name}')
    def asset(name: str):
        if name not in {'operator.js', 'operator.css', 'launcher.js', 'settings.js'}:
            raise Fault('asset_not_found', 'Recurso inexistente.', 404)
        path = Path(__file__).parent/'assets'/name
        if not path.is_file():
            raise Fault('asset_not_found', 'Recurso inexistente.', 404)
        return FileResponse(path)

    return app
