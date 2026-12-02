"""Optional same-origin Assistant panel; credentials and local fiscal data stay server-side."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import time
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from fastapi import Request
import httpx

from .core import DomainError, digest, period
from .permissions import decision, require
from .reception_archive import project
from .reception_configuration import preferences, target_company
from .reception_posting import existing_document
from .reception_service import RUN_SCOPE

PREFIX = '/api/companies/{cid}/assistant/v1'
RULES = {
    'xml_pending': ('read', 'Consultar pendências de XML'),
    'bookkeeping_preview': ('draft', 'Prévia para revisar a escrituração'),
    'book_document': ('write', 'Escriturar documentos conferidos'),
}
TOPICS = {
    'xml_pending': 'Como funciona a fila de documentos aguardando XML e a recepção DF-e?',
    'bookkeeping': 'Como funciona a revisão da prévia de escrituração fiscal e a confirmação?',
}
MAX_RECEIPTS = 100
MAX_METADATA_BYTES = 96_000
MAX_ENTRIES_PER_RECEIPT = 100
MAX_REPLY_BYTES = 96_000


def fail():
    return DomainError('Serviço do assistente indisponível. Os fluxos do Escriture continuam disponíveis.', 503, 'assistant_unavailable')


@dataclass(frozen=True)
class CoreClient:
    origin: str
    secret: bytes
    installation: str
    key_id: str = ''

    @classmethod
    def from_env(cls):
        if os.getenv('ESCRITURA_ASSISTANT_ENABLED') != '1':
            return None
        origin = os.getenv('ESCRITURA_ASSISTANT_URL', '')
        secret = os.getenv('ESCRITURA_ASSISTANT_SECRET', '').encode()
        installation = os.getenv('ESCRITURA_ASSISTANT_INSTALLATION', '')
        if not (re.fullmatch(r'[a-z][a-z0-9-]{1,47}', installation) and 32 <= len(secret) <= 512 and len(origin) <= 512
                and all(33 <= ord(ch) < 127 for ch in origin)
                and not re.search(r'[?#\\]', origin)):
            raise ValueError('Configuração inválida do Assistant Core.')
        try:
            u = urlsplit(origin)
            if (not u.hostname or u.username is not None or u.password is not None
                    or u.path not in ('', '/') or u.port == 0
                    or not (u.scheme == 'https' or (u.scheme == 'http' and u.hostname == 'core' and u.port == 8000))):
                raise ValueError()
            parsed = httpx.URL(origin)
            if str(parsed.host).lower() != u.hostname.lower():
                raise ValueError()
        except (ValueError, httpx.InvalidURL):
            raise ValueError('Configuração inválida do Assistant Core.') from None
        key_id = os.getenv('ESCRITURA_ASSISTANT_KEY_ID', '')
        if key_id and key_id != installation:
            raise ValueError('A chave deve identificar a própria instalação.')
        return cls(origin.rstrip('/'), secret, installation, key_id)

    def token(self, subject, cid, scope):
        def segment(value):
            return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).rstrip(b'=')
        now = int(time.time())
        parts = (segment({'alg': 'HS256', 'typ': 'JWT', **({'kid': self.key_id} if self.key_id else {})}), segment({
            'iss': 'escriture', 'aud': 'assistant-core',
            'sub': f'{self.installation}:{subject["id"]}', 'tenant': f'{self.installation}:{cid}', 'role': subject['role'],
            'scope': scope, 'iat': now, 'exp': now + 45, 'jti': str(uuid4()),
        }))
        data = b'.'.join(parts)
        signature = base64.urlsafe_b64encode(hmac.digest(self.secret, data, 'sha256')).rstrip(b'=')
        return b'.'.join((*parts, signature)).decode()

    def call(self, subject, cid, scope, body=None):
        # Scope and endpoint are chosen only by this code. Never copy a browser
        # request, host, cookie or extra header to the upstream.
        if scope.startswith('action:') and scope[7:] in RULES:
            endpoint = '/v1/authorizations/escriture/' + scope[7:]
            body = {}
        else:
            endpoint = {'catalog': '/v1/contracts', 'knowledge': '/v1/knowledge/escriture/answer'}[scope]
        method = 'GET' if scope == 'catalog' else 'POST'
        headers = {'Authorization': 'Bearer ' + self.token(subject, cid, scope), 'Accept': 'application/json', 'Accept-Encoding': 'identity'}
        deadline = time.monotonic() + 8
        try:
            with httpx.Client(trust_env=False, follow_redirects=False,
                              timeout=httpx.Timeout(5.0, connect=2.0)) as client:
                with client.stream(method, self.origin + endpoint, headers=headers, json=body) as response:
                    if response.status_code == 403:
                        raise DomainError('Assistente não autorizado para este perfil e empresa.', 403, 'assistant_forbidden')
                    if (response.status_code != 200 or response.headers.get('content-type', '').split(';')[0] != 'application/json'
                            or response.headers.get('content-encoding', 'identity') != 'identity'):
                        raise fail()
                    total = bytearray()
                    for chunk in response.iter_bytes():
                        total.extend(chunk)
                        if len(total) > MAX_REPLY_BYTES or time.monotonic() > deadline:
                            raise fail()
                    result = json.loads(total)
                    if not isinstance(result, dict):
                        raise fail()
                    return result
        except (ValueError, httpx.HTTPError):
            raise fail() from None


def policy(core, request, cid, conn=None):
    session = request.state.session
    competence = period(session['period'])
    if (session['active_company_id'] != cid or session['module'] != 'fiscal'
            or request.headers.get('X-Assistant-Period') != competence):
        raise DomainError('Abra novamente o assistente na empresa e competência fiscal ativas.', 409, 'stale_context')
    if request.query_params:
        raise DomainError('A consulta usa apenas o contexto fiscal ativo.', 422, 'invalid_request')
    if conn is None:
        with core.db.read(snapshot=True) as read:
            return policy(core, request, cid, read)
    live = conn.execute('''SELECT s.active_company_id,s.period,s.module,u.id,u.role,u.active
        FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?''',
        (digest(request.state.token.encode()), time.time())).fetchone()
    if not live or not live['active'] or live['id'] != session['user']['id']:
        raise DomainError('Entre novamente no sistema.', 401, 'unauthenticated')
    if live['active_company_id'] != cid or live['period'] != competence or live['module'] != 'fiscal':
        raise DomainError('O contexto fiscal mudou. Abra novamente o assistente.', 409, 'stale_context')
    require(conn, live['id'], cid, 'fiscal.imports', 'read')
    preview = all(decision(conn, live['id'], cid, routine, action)['allowed']
                  for routine, action in [('fiscal.imports', 'import'), ('fiscal.documents', 'book')])
    return {'id': live['id'], 'role': live['role']}, competence, preview


def catalog(client, user, cid):
    result = client.call(user, cid, 'catalog')
    if result.get('contract_version') != '1.0' or not isinstance(result.get('apps'), list):
        raise fail()
    apps = [app for app in result['apps'] if isinstance(app, dict) and app.get('app') == 'escriture']
    if len(apps) != 1:
        if not apps:
            return set(), False
        raise fail()
    spec = apps[0]
    if spec.get('contract_version') != '1.0' or not isinstance(spec.get('actions'), list):
        raise fail()
    return {aid for aid, (mode, _label) in RULES.items() if sum(
        isinstance(item, dict) and item.get('id') == aid and item.get('mode') == mode
        and item.get('execution') == 'host' and (mode != 'write' or item.get('confirmation') == 'required')
        for item in spec['actions']) == 1
        and sum(isinstance(item, dict) and item.get('id') == aid for item in spec['actions']) == 1}, spec.get('knowledge') is True


def authorize(client, user, cid, action):
    result = client.call(user, cid, 'action:' + action)
    expected = {'contract_version': '1.0', 'app': 'escriture', 'action': action,
                'execution': 'host', 'mode': RULES[action][0]}
    if result.get('authorized') is not True or any(result.get(k) != value for k, value in expected.items()):
        raise fail()
    if RULES[action][0] == 'write' and result.get('confirmation') != 'required':
        raise fail()


class BookingSelection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    ids: list[int] = Field(min_length=1, max_length=100)


class BookingConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    preview_id: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')
    preview_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    reason: str = Field(min_length=3, max_length=1000)
    confirm: StrictBool


class BookingCancellation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    preview_id: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')


def summary(conn, cid, competence, preview):
    # This first slice is NF-e from DF-e for the registered matrix only.
    # Use the same immutable reception classification/identity. Never load an
    # original or make an official query to generate counts in the assistant.
    provider = 'nfe_distribution'
    environment = preferences(conn, cid)['nfe_environment']
    tax = target_company(conn, cid)['tax_id']
    rows = conn.execute('''SELECT key,created_at,
        CASE WHEN LENGTH(result_json)<=? THEN result_json ELSE NULL END as result_json
        FROM operations WHERE company_id=? AND scope=? AND result_json LIKE ? AND result_json LIKE ?
        ORDER BY created_at DESC,key DESC LIMIT ?''',
        (MAX_METADATA_BYTES, cid, RUN_SCOPE, '%"provider":"nfe_distribution",%',
         '%"environment":"' + environment + '",%', MAX_RECEIPTS + 1)).fetchall()
    incomplete = len(rows) > MAX_RECEIPTS
    items = []
    for row in rows[:MAX_RECEIPTS]:
        try:
            result = json.loads(row['result_json']) if row['result_json'] else None
        except ValueError:
            result = None
        if not isinstance(result, dict):
            incomplete = True
            continue
        if result.get('provider') != provider or result.get('environment') != environment:
            continue
        if result.get('target_tax_id') not in (None, tax):
            continue
        entries = result.get('entries', [])
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES_PER_RECEIPT:
            incomplete = True
            continue
        for item in entries:
            if not isinstance(item, dict) or item.get('kind') not in {'full_xml', 'summary'}:
                continue
            meta = item.get('catalog')
            if not isinstance(meta, dict):
                incomplete = True
                continue
            month = str(meta.get('issue_date') or '')[:7]
            key = str(meta.get('xml_access_key') or '')
            if not (re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', month)
                    and re.fullmatch(r'[0-9A-Z]{44}', key) and result.get('target_tax_id') == tax
                    and result.get('file_id') and re.fullmatch(r'[0-9]{15}', str(item.get('nsu')))
                    and re.fullmatch(r'[0-9a-f]{64}', str(item.get('sha256')))):
                incomplete = True
                continue
            if month == competence:
                items.append({**meta, 'receipt_key': row['key'], 'received_at': row['created_at'],
                              'target_tax_id': tax, 'nsu': item['nsu'], 'sha256': item['sha256'],
                              'kind': item['kind'], 'document_type': 'NFE', 'content_verified': True})
    awaiting = conflicts = candidates = 0
    for group in project(cid, provider, environment, items):
        full = {entry['sha256']: entry for entry in group['occurrences'] if entry['kind'] == 'full_xml'}
        if not full:
            awaiting += 1
        elif len(full) > 1:
            conflicts += 1
        elif preview:
            item = next(iter(full.values()))
            direction = {'issued': 'outgoing', 'received': 'incoming'}.get(item.get('direction'))
            if not direction:
                incomplete = True
            elif environment != 'production' or not existing_document(conn, cid, item['xml_access_key'], direction, tax):
                candidates += 1
    result = {'period': competence, 'awaiting_xml': awaiting, 'versions_pending_review': conflicts,
              'incomplete_coverage': incomplete}
    return result | {'eligible_for_review': candidates, 'external_write': False} if preview else result


def register(app, core):
    try:
        client = CoreClient.from_env()
    except ValueError:
        # Optional integration must not stop the workspace on misconfiguration.
        import logging
        logging.getLogger(__name__).warning('Assistant Core desativado: configuração inválida.')
        client = None
    enabled = client is not None and not app.state.demo
    app.state.assistant_enabled = enabled

    def verify(request, cid):
        if not enabled:
            raise DomainError('Assistente não habilitado nesta instalação.', 404, 'assistant_disabled')
        return policy(core, request, cid)

    @app.get(PREFIX + '/catalog')
    def discover(cid: int, request: Request):
        user, _competence, _preview = verify(request, cid)
        actions, knowledge = catalog(client, user, cid)
        actual, _competence, preview = verify(request, cid)
        if user != actual:
            raise DomainError('O perfil de acesso mudou. Reabra o assistente.', 409, 'stale_context')
        with core.db.read() as conn:
            can_book = all(decision(conn, actual['id'], cid, 'fiscal.documents', a)['allowed'] for a in ('read', 'book'))
        return {'contract_version': '1.0', 'actions': [
            {'id': aid, 'mode': mode, 'label': label} for aid, (mode, label) in RULES.items()
            if aid in actions and (aid != 'bookkeeping_preview' or preview) and (aid != 'book_document' or can_book)],
            'topics': list(TOPICS) if knowledge else []}

    @app.get(PREFIX + '/actions/{action}')
    def run(cid: int, request: Request, action: Literal['xml_pending', 'bookkeeping_preview']):
        user, _competence, preview = verify(request, cid)
        is_preview = action == 'bookkeeping_preview'
        if is_preview and not preview:
            raise DomainError('Sem acesso à revisão de escrituração desta empresa.', 403, 'assistant_forbidden')
        actions, _knowledge = catalog(client, user, cid)
        if action not in actions:
            raise DomainError('Ação não autorizada para este perfil e empresa.', 403, 'assistant_forbidden')
        authorize(client, user, cid, action)
        with core.db.read(snapshot=True) as conn:
            actual, competence, preview = policy(core, request, cid, conn)
            if user != actual or (is_preview and not preview):
                raise DomainError('A permissão foi alterada.', 403, 'assistant_forbidden')
            return summary(conn, cid, competence, is_preview)

    def booking_access(request, cid):
        user, competence, _ = verify(request, cid)
        with core.db.read() as conn:
            for action in ('read', 'book'):
                require(conn, user['id'], cid, 'fiscal.documents', action)
        authorize(client, user, cid, 'book_document')
        return user, competence

    def booking_service(request, cid, user):
        from .bulk_operations import BulkOperations

        class AssistantBooking(BulkOperations):
            def _authorize(self, conn, company_id, uid, req):
                actual, competence, _ = policy(core, request, company_id, conn)
                if (actual != user or req['kind'] != 'documents' or req['action'] != 'book'
                        or req['period'] != competence or req.get('scope') != 'selection'
                        or not 1 <= len(req['ids']) <= 100):
                    raise DomainError('Prévia incompatível com a ação e o contexto ativos.', 409, 'stale_context')
                super()._authorize(conn, company_id, uid, req)
        return AssistantBooking(core)

    @app.get(PREFIX + '/bookable-documents')
    def bookable(cid: int, request: Request):
        user, _ = booking_access(request, cid)
        with core.db.read(snapshot=True) as conn:
            actual, competence, _ = policy(core, request, cid, conn)
            if actual != user:
                raise DomainError('Perfil alterado. Reabra o assistente.', 409, 'stale_context')
            require(conn, user['id'], cid, 'fiscal.documents', 'read')
            rows = conn.execute("""SELECT id,number,series,model,partner_name,total_cents,posting_date,version
                FROM documents WHERE company_id=? AND period=? AND status='reviewed' ORDER BY posting_date,id LIMIT 101""",
                (cid, competence)).fetchall()
            return {'items': [dict(row) for row in rows[:100]], 'truncated': len(rows) > 100}

    @app.post(PREFIX + '/operations/book-document/preview')
    def booking_preview(cid: int, request: Request, payload: BookingSelection):
        user, competence = booking_access(request, cid)
        result = booking_service(request, cid, user).preview(cid, {
            'kind': 'documents', 'action': 'book', 'period': competence, 'ids': payload.ids},
            user['id'], request.state.session['user']['username'])
        return result | {'status':'pending'}

    @app.post(PREFIX + '/operations/book-document/confirm')
    def booking_confirm(cid: int, request: Request, payload: BookingConfirmation):
        if payload.confirm is not True:
            raise DomainError('Confirme explicitamente a escrituração apresentada.', 422, 'confirmation_required')
        user, _ = booking_access(request, cid)
        result = booking_service(request, cid, user).confirm(cid, payload.model_dump(exclude={'confirm'}),
            user['id'], request.state.session['user']['username'])
        return result | {'status':'confirmed'}

    @app.post(PREFIX + '/operations/book-document/cancel')
    def booking_cancel(cid: int, request: Request, payload: BookingCancellation):
        # Cancellation is local and remains possible during a Core outage.
        user, _competence, _ = verify(request, cid)
        with core.db.transaction() as conn:
            actual, _, _ = policy(core, request, cid, conn)
            if actual != user:
                raise DomainError('Perfil alterado.', 409, 'stale_context')
            saved = conn.execute('''SELECT * FROM bulk_previews WHERE id=? AND company_id=?
                AND user_id=? AND token_hash=?''',
                (payload.preview_id, cid, user['id'], digest(request.state.token.encode()))).fetchone()
            if not saved:
                raise DomainError('Prévia não encontrada nesta sessão e empresa.', 404, 'preview_missing')
            booking_service(request, cid, user)._authorize(conn, cid, user['id'], json.loads(saved['request_json']))
            if saved['result_json'] is not None:
                raise DomainError('Operação já confirmada. Consulte os documentos escriturados.', 409, 'already_confirmed')
            conn.execute('UPDATE bulk_previews SET expires_at=0 WHERE id=?', (payload.preview_id,))
        return {'id':payload.preview_id, 'status':'cancelled', 'cancelled': True}

    @app.get(PREFIX + '/knowledge/{topic}')
    def knowledge(cid: int, request: Request, topic: Literal['xml_pending', 'bookkeeping']):
        user, _competence, _preview = verify(request, cid)
        _actions, allowed = catalog(client, user, cid)
        if not allowed:
            raise DomainError('Orientação não autorizada para este perfil e empresa.', 403, 'assistant_forbidden')
        result = client.call(user, cid, 'knowledge', {'question': TOPICS[topic]})
        actual, _competence, _preview = verify(request, cid)
        if user != actual:
            raise DomainError('O perfil de acesso mudou. Reabra o assistente.', 409, 'stale_context')
        answer = result.get('answer')
        sources = result.get('sources')
        if not isinstance(answer, str) or len(answer) > 12_000 or not isinstance(sources, list):
            raise fail()
        verified_shape = [
            {'title': item['title'][:160], 'revision': item['revision'][:80]} for item in sources[:3]
            if isinstance(item, dict) and isinstance(item.get('title'), str) and isinstance(item.get('revision'), str)]
        if not verified_shape or any(re.search(r'\b(?:demo|demonstração)\b', row['title'], re.I) for row in verified_shape):
            answer = ('Ainda não há orientação operacional publicada para este tópico. '
                      'Para conferir o fluxo real, use a tela de DF-e do Escriture.')
        return {'answer': answer, 'sources': verified_shape}
