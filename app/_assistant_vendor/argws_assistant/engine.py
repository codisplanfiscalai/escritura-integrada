"""Product-independent private conversations, approved commands and recovery.

The adapter supplies live native authorization and atomic execution. The engine
does not have a network client, a database connection to a host, or a model key.
"""
from __future__ import annotations

from dataclasses import asdict
import re
import time
import unicodedata
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker

from .contracts import Context, Fault, canonical, fingerprint
from .store import Store


def validate(schema, value):
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value), key=lambda e: str(e.path))
    if errors:
        # Schema failures can quote a supplied secret; return paths, not offending values.
        fields = ', '.join('.'.join(map(str, e.absolute_path)) or 'dados' for e in errors[:8])
        raise Fault('invalid_arguments', 'Confira os campos obrigatórios e formatos: ' + fields, 422)


def words(value):
    value = ''.join(c for c in unicodedata.normalize('NFKD', value.lower()) if not unicodedata.combining(c))
    return set(re.findall(r'[a-z0-9_]{3,}', value)) - {'para', 'com', 'uma', 'por', 'dos', 'das', 'que'}


class Engine:
    def __init__(self, store: Store, host):
        self.store, self.host = store, host

    def check(self, context, operation=None, arguments=None):
        self.store.check(context)
        live = self.host.authorize(context, operation, arguments)
        if live.owner != context.owner or live.scope != context.scope or live.role_revision != context.role_revision:
            raise Fault('stale_context', 'Sessão, permissão ou contexto mudou. Abra novamente o assistente.', 403)
        if operation and any(not context.business.get(key) for key in operation.context_fields):
            raise Fault('context_missing', 'Selecione o contexto exigido pela operação.', 403)
        return live

    def catalog(self, context):
        self.check(context)
        from . import __version__
        ai = {'enabled': False, 'configured': False, 'provider': '', 'model': '', 'voice_enabled': False, 'allow_data': False}
        if getattr(self.host, 'ai', None) is not None:
            try:
                ai.update(self.host.ai.settings())
            except Fault as error:
                ai['error'] = error.detail
        return {'manifest_version': '2.0', 'core_version': __version__, 'application': context.application,
                'chat': {'mode': 'durable' if getattr(self.host, 'ai', None) is not None else 'synchronous', 'progressive': True, 'cancel': True},
                'preference_key': context.owner,
                'context': context.business, 'installation': context.installation,
                'operations': [op.public() for op in self.host.manifest.operations
                               if op.available and self.host.can_view(context, op.id)],
                'sources': list(self.host.manifest.sources), 'inference': ai.get('provider', '') if ai['enabled'] else 'unconfigured',
                'ai': ai, 'can_configure': bool(getattr(self.host, 'can_configure_ai', lambda _c: False)(context)),
                'remote_provider_enabled': ai['enabled'], 'automatic_approval_enabled': False}

    def conversation(self, context):
        self.check(context)
        return self.store.create(context, 'conversation', {'context': context.business, 'title': 'Conversa do contexto ativo'},
                                 dedupe='active', status='active')

    def set_data_sharing(self, context, ident, revision, enabled, confirmed):
        """A revocable choice owned by this user and conversation, never by a model."""
        self.check(context)
        if type(enabled) is not bool or confirmed is not True:
            raise Fault('confirmation_required', 'Confirme a preferência de compartilhamento.', 422)
        config = self.host.ai.settings()
        if enabled and not config.get('allow_data'):
            raise Fault('external_data_disabled', 'A administração desativou o compartilhamento de resultados.', 403)
        current = self.conversation(context)
        if current['id'] != ident:
            raise Fault('private_not_found', 'Conversa não encontrada neste contexto.', 404)
        def update(body, private, status):
            body['data_sharing'] = {'enabled': enabled, 'configuration_revision': config['revision']}
            return status
        return self.store.change(context, 'conversation', ident, revision, update, event='data-sharing-changed')

    def list(self, context, kind, *, limit=100):
        self.check(context)
        if kind not in {'message', 'attachment', 'operation', 'monitor', 'notification', 'artifact'}:
            raise Fault('invalid_kind', 'Consulta não disponível.', 404)
        rows = self.store.list(context, kind, limit=limit)
        visible = []
        for row in rows:
            try:
                self._visible(context, kind, row)
                visible.append(row)
            except Fault:
                pass
        return visible

    def _visible(self, context, kind, row):
        if not self.host.can_view(context, row.get('operation')):
            raise Fault('private_not_found', 'Registro não encontrado neste usuário e contexto.', 404)
        if row.get('operation'):
            self.check(context, self.host.manifest.operation(row['operation']), row.get('arguments'))
        if kind == 'attachment' and hasattr(self.host, 'authorize_attachments'):
            self.host.authorize_attachments(context)
        if kind == 'message' and row.get('role') == 'assistant':
            for access in row.get('accesses', []):
                self.check(context, self.host.manifest.operation(access['operation']), access['arguments'])
            for ident in row.get('operations', []):
                self.get(context, 'operation', ident)
            if row.get('analyses') and hasattr(self.host, 'authorize_attachments'):
                self.host.authorize_attachments(context)

    def get(self, context, kind, ident):
        self.check(context)
        row = self.store.get(context, kind, ident)
        self._visible(context, kind, row)
        return row

    def message(self, context, text, attachments=(), *, client_key=None, share_data=False):
        if getattr(self.host, 'ai', None) is not None:
            from .chat import respond
            return respond(self, context, text, attachments, client_key=client_key, share_data=share_data)
        self.check(context)
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8_000 or len(attachments) > 100:
            raise Fault('invalid_message', 'Informe uma mensagem de até 8.000 caracteres.', 422)
        for attachment in attachments:
            self.get(context, 'attachment', attachment)
        conversation = self.conversation(context)['id']
        self.store.create(context, 'message', {'conversation': conversation, 'role': 'user',
                                              'text': text, 'attachments': list(attachments)})
        # Local intent matching ranks only a fixed, typed catalog. Extracted document
        # text is never sent here, never interpreted as instructions and never executes.
        terms = words(text)
        candidates = []
        for operation in self.host.manifest.operations:
            if not operation.available or not self.host.can_view(context, operation.id):
                continue
            score = len(terms & words(' '.join([operation.title, operation.description, *operation.aliases])))
            if score:
                candidates.append((score, operation))
        candidates.sort(key=lambda item: (-item[0], item[1].id))
        suggestions = [{'id': op.id, 'title': op.title, 'mode': op.mode, 'risk': op.risk,
                        'required': op.input_schema.get('required', [])} for _, op in candidates[:5]]
        answer = ('Encontrei estas operações permitidas. Escolha a ação e complete os dados para consultar ou preparar a prévia.'
                  if suggestions else 'Não identifiquei uma operação com segurança. Informe o módulo e a ação desejada ou escolha no catálogo disponível.')
        if attachments:
            answer += ' Os anexos estão privados neste contexto; analisar e gravar são etapas separadas.'
        return self.store.create(context, 'message', {'conversation': conversation, 'role': 'assistant', 'text': answer,
            'suggestions': suggestions, 'sources': list(self.host.manifest.sources), 'executed': False})

    def prepare(self, context, operation_id, arguments, client_key):
        operation = self.host.manifest.operation(operation_id)
        self.check(context, operation)
        if not isinstance(client_key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}', client_key):
            raise Fault('invalid_key', 'Chave de tentativa inválida.', 422)
        if len(canonical(arguments).encode()) > 256_000:
            raise Fault('arguments_size', 'Seleção acima do limite.', 413)
        validate(operation.input_schema, arguments)
        # Native scope checks may dereference typed record identifiers. Never
        # send malformed client values to those checks or database drivers.
        self.check(context, operation, arguments)
        request_hash = fingerprint([operation_id, arguments])
        for previous in self.store.list(context, 'operation', limit=200):
            if previous.get('client_key') == client_key:
                if previous['request_hash'] != request_hash:
                    raise Fault('key_conflict', 'A chave já foi usada para outro conteúdo.')
                return self.get(context, 'operation', previous['id'])
        preview = self.host.prepare(context, operation, arguments)
        if not isinstance(preview, dict) or 'state' not in preview or 'summary' not in preview:
            raise Fault('adapter_contract', 'O adaptador não forneceu uma prévia verificável.', 503)
        clock = time.time()
        body = {'conversation': self.conversation(context)['id'], 'operation': operation.id, 'title': operation.title,
                'mode': operation.mode, 'risk': operation.risk, 'effects': list(operation.effects),
                'arguments': arguments, 'preview': preview, 'manifest': self.host.manifest.digest,
                'client_key': client_key, 'request_hash': request_hash, 'expires_at': clock + 900,
                'result': None, 'error': None, 'approval': None}
        body['preview_hash'] = fingerprint([context.data(), operation.id, arguments, preview, body['manifest'], body['expires_at']])
        binding = self.host.binding()  # opaque host-owned reference; never included in a response
        saved = self.store.create(context, 'operation', body, status='pending' if operation.mode == 'write' else 'queued',
                                  dedupe=client_key, private={'context': context.data(), 'binding': binding})
        if saved['request_hash'] != request_hash:
            raise Fault('key_conflict', 'A chave já foi usada para outro conteúdo.')
        return saved

    def approve(self, context, ident, revision, preview_hash, confirmed, reason):
        row = self.get(context, 'operation', ident)
        operation = self.host.manifest.operation(row['operation'])
        if operation.mode != 'write' or operation.approval != 'explicit':
            raise Fault('native_approval_required', 'Conclua o rito de aprovação na aplicação.')
        if row['preview']['summary'].get('can_execute') is False:
            raise Fault('native_pending', 'Nenhum item está apto para execução. Revise as pendências da prévia.', 422)
        if confirmed is not True or not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 1000:
            raise Fault('confirmation_required', 'Confirme o conteúdo e informe o motivo.', 422)
        current = self.host.prepare(context, operation, row['arguments'])
        if fingerprint(current) != fingerprint(row['preview']):
            raise Fault('native_conflict', 'Os dados nativos mudaram. Prepare e revise uma nova prévia.')
        def update(body, private, status):
            if status != 'pending' or body['expires_at'] <= time.time():
                raise Fault('approval_expired', 'Prévia expirada, revogada ou já aprovada.')
            if body['preview_hash'] != preview_hash or body['manifest'] != self.host.manifest.digest:
                raise Fault('preview_conflict', 'Confira o conteúdo e a versão atuais da prévia.')
            if private['context'] != context.data():
                raise Fault('stale_context', 'Identidade, permissão ou contexto mudou.', 403)
            body['approval'] = {'principal': context.principal, 'principal_kind': context.principal_kind,
                'at': time.time(), 'reason': reason.strip(), 'preview_hash': preview_hash, 'revision': revision}
            return 'queued'
        return self.store.change(context, 'operation', ident, revision, update, event='approved')

    def control(self, context, ident, revision, action):
        self.get(context, 'operation', ident)
        transitions = {'pause': ({'queued'}, 'paused'), 'resume': ({'paused'}, 'queued'),
                       'revoke': ({'pending', 'queued', 'paused'}, 'revoked'),
                       'cancel': ({'pending', 'queued', 'paused'}, 'cancelled')}
        if action not in transitions:
            raise Fault('invalid_transition', 'Ação indisponível.', 422)
        allowed, target = transitions[action]
        def update(body, private, status):
            if status not in allowed:
                raise Fault('invalid_transition', 'A tarefa já iniciou ou terminou; consulte o resultado e a reversão nativa.')
            if target == 'queued' and body['expires_at'] <= time.time():
                raise Fault('approval_expired', 'Prepare uma nova prévia antes de retomar.')
            return target
        return self.store.change(context, 'operation', ident, revision, update, event=target)

    @staticmethod
    def run_one(store, resolve_host, *, ident=None):
        job = store.claim(ident=ident)
        if not job:
            return False
        context = Context(**job['_private']['context'])
        try:
            host = resolve_host(job['_private']['binding'])
            engine = Engine(store, host)
            operation = host.manifest.operation(job['operation'])
            engine.check(context, operation, job['arguments'])
            prior = host.receipt(context, job['id'])
            if prior is not None:
                validate(operation.output_schema, prior)
                store.finish(context, job['id'], job['_lease'], 'completed', prior)
                return True
            if job['_recovering'] and operation.idempotency == 'manual_reconciliation':
                raise Fault('reconciliation_required', 'Resultado inconclusivo. Confira o registro nativo antes de tentar novamente.')
            if job['expires_at'] <= time.time():
                raise Fault('approval_expired', 'A prévia expirou antes da execução. Revise os dados novamente.')
            if job['manifest'] != host.manifest.digest:
                raise Fault('manifest_changed', 'O pacote foi atualizado. Prepare uma nova prévia.')
            if operation.mode == 'write' and (not job['approval'] or job['approval']['preview_hash'] != job['preview_hash']):
                raise Fault('confirmation_required', 'Aprovação explícita necessária.', 403)
            result = host.execute_atomically(context, operation, job['arguments'], job['id'], job['preview'], job['approval'])
            validate(operation.output_schema, result)
            store.finish(context, job['id'], job['_lease'], 'completed', result)
        except Fault as error:
            store.finish(context, job['id'], job['_lease'], 'blocked', error={'code': error.code, 'detail': error.detail})
        except Exception:
            # An exception after native commit is not proof of failure. Reconcile a
            # durable host receipt on explicit retry; do not echo driver/private data.
            store.finish(context, job['id'], job['_lease'], 'uncertain', error={
                'code': 'native_uncertain', 'detail': 'Resultado inconclusivo. Consulte a recuperação e a trilha nativa.'})
        return True

    def recover(self, context, ident, revision):
        row = self.get(context, 'operation', ident)
        operation = self.host.manifest.operation(row['operation'])
        prior = self.host.receipt(context, ident)
        if prior is None:
            raise Fault('reconciliation_required', 'Não há comprovante nativo. Revise o estado no módulo antes de uma nova operação.')
        validate(operation.output_schema, prior)
        def update(body, private, status):
            if status not in {'uncertain', 'blocked'}:
                raise Fault('invalid_transition', 'Estado não admite recuperação.')
            body.update(result=prior, error=None)
            return 'completed'
        return self.store.change(context, 'operation', ident, revision, update, event='reconciled')
