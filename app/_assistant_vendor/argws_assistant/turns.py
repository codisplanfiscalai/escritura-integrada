"""Durable, private chat turns. Closing the window never resends paid inference.

Queued turns may start after restart. An interrupted running inference is marked
for review, never automatically replayed. Native writes still require approval.
"""
import json
import re
import secrets
import time
from uuid import uuid4

from .contracts import Context, Fault, canonical, fingerprint

ACTIVE = {'queued', 'running'}
LEASE_SECONDS = 180


class Turns:
    def __init__(self, engine):
        self.engine, self.store = engine, engine.store

    def enqueue(self, context, text, attachments=(), *, client_key=None, share_data=False):
        self.engine.check(context)
        config = self.engine.host.ai.settings()
        if not config.get('enabled') or not config.get('configured'):
            raise Fault('ai_not_configured', 'Configure a IA nos parâmetros do assistente para iniciar a conversa.', 503)
        if type(share_data) is not bool or (share_data and not config.get('allow_data')):
            raise Fault('external_data_disabled', 'O compartilhamento de resultados está desativado.', 403)
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000 or len(attachments) > 100:
            raise Fault('invalid_message', 'Informe uma mensagem de até 8.000 caracteres.', 422)
        for ident in attachments:
            self.engine.get(context, 'attachment', ident)
        key = client_key or uuid4().hex
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}', key):
            raise Fault('invalid_key', 'Chave de mensagem inválida.', 422)
        conversation = self.engine.conversation(context)
        body = {'conversation': conversation['id'], 'text': text.strip(), 'attachments': list(attachments),
                'client_key': key, 'share_data': share_data, 'partial_text': '', 'phase': 'queued',
                'operations': [], 'accesses': [], 'analyses': [], 'message': None, 'error': None}
        body['request_hash'] = fingerprint([text.strip(), list(attachments), share_data])
        private = {'context': context.data(), 'binding': self.engine.host.binding(),
                   'configuration_revision': config['revision'], 'conversation_revision': conversation['revision']}
        ident, clock = str(uuid4()), time.time()
        existing = False
        with self.store.transaction() as conn:
            previous = conn.execute("SELECT * FROM objects WHERE kind='turn' AND scope=? AND owner=? AND dedupe=?",
                                    (context.scope, context.owner, key)).fetchone()
            if previous:
                row = self.store.view(previous)
                if row['request_hash'] != body['request_hash']:
                    raise Fault('key_conflict', 'A chave da mensagem já identifica outro pedido.')
                ident, existing = row['id'], True
            if not existing and conn.execute("SELECT 1 FROM objects WHERE kind='turn' AND scope=? AND owner=? AND state IN ('queued','running')",
                            (context.scope, context.owner)).fetchone():
                raise Fault('turn_in_progress', 'Aguarde a resposta atual ou interrompa antes de enviar outro pedido.')
            if not existing:
                conn.execute('''INSERT INTO objects(id,kind,owner,scope,body,private,state,created_at,updated_at,dedupe)
                    VALUES(?,'turn',?,?,?,?,'queued',?,?,?)''',
                    (ident, context.owner, context.scope, canonical(body), canonical(private), clock, clock, key))
        # The synchronous compatibility route uses the same dedupe key.
        self.store.create(context, 'message', {'conversation': conversation['id'], 'role': 'user',
            'text': text.strip(), 'attachments': list(attachments), 'share_data': share_data, 'client_key': key}, dedupe=key)
        return self.get(context, ident)

    def _guard(self, context, row, private):
        if row['status'] not in ACTIVE:
            raise Fault('turn_cancelled', 'Resposta interrompida. As operações já preparadas permanecem disponíveis.', 409)
        if time.time()-row['created_at'] > 900:
            raise Fault('turn_expired', 'A resposta atingiu o prazo. Confira os resultados antes de reenviar.', 409)
        if private['context'] != context.data():
            raise Fault('stale_context', 'A sessão ou permissão mudou.', 403)
        if self.engine.conversation(context)['revision'] != private['conversation_revision']:
            raise Fault('data_consent_changed', 'A preferência da conversa mudou. Envie um novo pedido.', 409)
        if self.engine.host.ai.settings()['revision'] != private['configuration_revision']:
            raise Fault('ai_configuration_changed', 'A configuração de IA mudou. Envie um novo pedido.', 409)

    def get(self, context, ident):
        self.engine.check(context)
        row = self.store.get(context, 'turn', ident)
        self.engine._visible(context, 'message', row | {'role': 'assistant'})
        if row['status'] in ACTIVE:
            self._guard(context, row, self.store.private(context, 'turn', ident))
        return row

    def list(self, context):
        result = []
        for row in self.store.list(context, 'turn', limit=8):
            try:
                result.append(self.get(context, row['id']))
            except Fault:
                pass
        return result

    def cancel(self, context, ident):
        self.engine.check(context)
        with self.store.transaction() as conn:
            row = self.store.owned(conn, context, 'turn', ident)
            if row['state'] in ACTIVE:
                body = json.loads(row['body'])
                body.update(phase='cancelled', error={'code': 'turn_cancelled',
                    'detail': 'Resposta interrompida. Propostas e operações existentes foram preservadas.'})
                conn.execute("UPDATE objects SET body=?,state='cancelled',revision=revision+1,updated_at=? WHERE id=?",
                             (canonical(body), time.time(), ident))
                conn.execute("UPDATE objects SET state='cancelled' WHERE kind='plan' AND scope=? AND owner=? AND dedupe=? AND state='running'",
                             (context.scope, context.owner, body['client_key']))
        return self.get(context, ident)

    @staticmethod
    def run_one(store, resolve_host):
        clock, lease = time.time(), secrets.token_urlsafe(32)
        with store.transaction() as conn:
            # Inference may have been billed before a crash. Do not retry it.
            for stale in conn.execute("SELECT * FROM objects WHERE kind='turn' AND state='running' AND lease_until<?", (clock,)).fetchall():
                body = json.loads(stale['body'])
                body.update(phase='interrupted', error={'code': 'turn_interrupted',
                    'detail': 'A resposta foi interrompida pelo reinício. Confira as propostas antes de enviar outro pedido.'})
                conn.execute("UPDATE objects SET body=?,state='interrupted',revision=revision+1,updated_at=? WHERE id=?",
                             (canonical(body), clock, stale['id']))
                conn.execute("UPDATE objects SET state='interrupted' WHERE kind='plan' AND scope=? AND owner=? AND dedupe=? AND state='running'",
                             (stale['scope'], stale['owner'], body['client_key']))
            row = conn.execute("SELECT * FROM objects WHERE kind='turn' AND state='queued' ORDER BY created_at,id LIMIT 1").fetchone()
            if row is None:
                return False
            conn.execute("UPDATE objects SET state='running',lease=?,lease_until=?,revision=revision+1,updated_at=? WHERE id=?",
                         (lease, clock+LEASE_SECONDS, clock, row['id']))
            task, private = store.view(row), json.loads(row['private'])
        context = Context(**private['context'])
        message, failure = None, None
        try:
            from .engine import Engine
            from .chat import respond
            engine = Engine(store, resolve_host(private['binding']))
            turns = Turns(engine)
            partial, last_write = '', 0
            def guard():
                current = store.get(context, 'turn', task['id'])
                engine.check(context)
                turns._guard(context, current, private)
            def publish(event):
                nonlocal partial, last_write
                if event['type'] == 'text':
                    partial = (partial+event['delta'])[:32000]
                elif event.get('clear_text'):
                    partial = ''
                now = time.monotonic()
                if event['type'] in {'text', 'heartbeat'} and now-last_write < .15:
                    return
                with store.transaction() as conn:
                    current = store.owned(conn, context, 'turn', task['id'])
                    if current['state'] != 'running' or current['lease'] != lease:
                        raise Fault('turn_cancelled', 'Resposta interrompida.', 409)
                    body = json.loads(current['body'])
                    body['partial_text'] = partial
                    for key in ('phase', 'label', 'operations', 'accesses', 'analyses'):
                        if key in event:
                            body[key] = event[key]
                    conn.execute('UPDATE objects SET body=?,revision=revision+1,updated_at=?,lease_until=? WHERE id=?',
                                 (canonical(body), time.time(), time.time()+LEASE_SECONDS, task['id']))
                last_write = now
            guard()
            message = respond(engine, context, task['text'], task['attachments'], client_key=task['client_key'],
                              share_data=task['share_data'], on_event=publish, guard=guard)
            failure = message.get('error')
        except Fault as error:
            failure = {'code': error.code, 'detail': error.detail}
        except Exception:
            failure = {'code': 'turn_interrupted', 'detail': 'A resposta foi interrompida. Confira os resultados antes de reenviar.'}
        with store.transaction() as conn:
            current = store.owned(conn, context, 'turn', task['id'])
            if current['lease'] == lease and current['state'] in {'running', 'cancelled'}:
                body = json.loads(current['body'])
                body.update(message=message['id'] if message else None, partial_text='', error=failure or body.get('error'))
                status = 'cancelled' if current['state'] == 'cancelled' else 'failed' if failure else 'completed'
                body['phase'] = status
                conn.execute('UPDATE objects SET body=?,state=?,lease=NULL,lease_until=NULL,revision=revision+1,updated_at=? WHERE id=?',
                             (canonical(body), status, time.time(), task['id']))
        return True
