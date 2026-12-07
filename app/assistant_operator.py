"""Embedded operator: private preparation, native fiscal services and atomic receipts.

Business writes always use BusinessCore. This adapter owns no parallel ledger.
"""
from __future__ import annotations
import base64
import calendar
from contextlib import contextmanager
from dataclasses import replace
import re
import copy
import json
import threading
import time
from pathlib import Path
from fastapi import Request
from fastapi.responses import JSONResponse

from ._assistant_vendor.argws_assistant.contracts import Context, Fault, Manifest, Operation, fingerprint
from ._assistant_vendor.argws_assistant.engine import Engine
from ._assistant_vendor.argws_assistant.store import Store
from ._assistant_vendor.argws_assistant.vault import Vault, local_cipher
from . import __version__
from .core import DomainError, company_row, digest, pack, now, audit
from .db import request_context, validate_context
from .permissions import require, decision
from .assistant_scope import SCOPE, resolve as resolve_target
from . import assistant_native

PREFIX = '/api/companies/{cid}/assistant/v2'
EMPTY = {'type': 'object', 'properties': {}, 'additionalProperties': False}


def schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def operation(ident, title, permissions, inputs=EMPTY, *, write=False, effects=(), risk='low', source='app/core.py', module='fiscal'):
    if ident != assistant_native.CREATE_COMPANY:
        inputs = inputs | {'properties': {'scope': SCOPE} | inputs.get('properties', {})}
    description = title + '. Escopo opcional resolve empresa por nome/código e competência ou intervalo, sem trocar a navegação. Omitir segue a seleção da tela (livre = exercício inteiro).'
    return Operation(ident, module, title, description, inputs, {'type': 'object'}, tuple(permissions),
        ('company', 'branch', 'period', 'environment', 'module'), risk, tuple(effects),
        mode='write' if write else 'read', approval='explicit' if write else 'none',
        source={'path': source, 'version': 'native-package'}, reversal='native_handoff' if write else 'not_applicable',
        idempotency='native_transaction' if write else 'read_only')


ITEM = schema({'attachment_id': {'type': 'string', 'format': 'uuid'},
    'selected': {'type': 'array', 'minItems': 1, 'maxItems': 500, 'uniqueItems': True, 'items': {'type': 'string', 'pattern': '^documents:[0-9]+$'}},
    'document_overrides': {'type': 'object'}, 'cfop_mappings': {'type': 'object'},
    'purchase_destination': {'type': 'string', 'maxLength': 80}, 'total_review': {'type': 'object'}}, ('attachment_id', 'selected'))
PAGE = schema({'page': {'type': 'integer', 'minimum': 1, 'default': 1},
               'page_size': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 25}})
INBOX = schema(PAGE['properties'] | {
    'origin': {'type': 'string', 'enum': ['all', 'NF-Stock', 'ERP', 'Agente'], 'default': 'all'},
    'query': {'type': 'string', 'maxLength': 160},
    'exclude': {'type': 'array', 'maxItems': 100, 'items': {'type': 'string', 'maxLength': 180}},
    'purchase_destination': {'type': 'string', 'maxLength': 80},
    'cfop_mappings': {'type': 'object', 'additionalProperties': {'type': 'string', 'pattern': '^[0-9]{4}$'}},
    'total_review': {'type': 'object'},
})
OPS = (
    operation('fiscal.year.book', 'Escriturar o ano inteiro da empresa, de janeiro a dezembro, incluindo matriz e filiais ou o estabelecimento solicitado, documentos importados e XMLs sincronizados',
        ('fiscal.documents:book','fiscal.documents:read','fiscal.imports:read','fiscal.imports:import'),
        schema({'scope': SCOPE | {'required': ['year'], 'properties': {k: SCOPE['properties'][k] for k in ('year','company','branch')}},
                **{k: INBOX['properties'][k] for k in ('cfop_mappings','purchase_destination','total_review')}}, ('scope',)),
        write=True, effects=('native_import','native_fiscal_bookkeeping'), risk='high', source='app/assistant_year.py'),
    operation('fiscal.inbox.list', 'Consultar XMLs já sincronizados na recepção, inclusive NF-Stock, por empresa e intervalo',
        ('fiscal.imports:read',), INBOX, source='app/intake.py'),
    operation('fiscal.inbox.book', 'Preparar e escriturar XMLs sincronizados por critérios, sem pedir upload nem identificadores internos',
        ('fiscal.imports:read', 'fiscal.imports:import', 'fiscal.documents:book'), INBOX,
        write=True, effects=('native_import', 'native_fiscal_bookkeeping'), risk='high', source='app/intake.py'),
    operation('fiscal.documents.list', 'Consultar documentos da competência', ('fiscal.documents:read',), PAGE),
    operation('fiscal.attachments.book', 'Escriturar XMLs anexados e revisados', ('fiscal.imports:import', 'fiscal.documents:book'),
        schema({'items': {'type': 'array', 'minItems': 1, 'maxItems': 100, 'items': ITEM}}, ('items',)),
        write=True, effects=('native_import', 'native_fiscal_bookkeeping'), risk='high', source='app/fiscal_import.py'),
    operation('fiscal.documents.correct', 'Corrigir documento fiscal pelo fluxo nativo', ('fiscal.documents:edit',),
        schema({'id': {'type': 'integer', 'minimum': 1}, 'version': {'type': 'integer', 'minimum': 1},
                'changes': {'type': 'object', 'minProperties': 1, 'properties': {
                    'posting_date': {'type': 'string', 'format': 'date'}, 'receipt_date': {'type': ['string', 'null']},
                    'cfop': {'type': 'string', 'pattern': '^[0-9]{4}$'}, 'fiscal_treatment': {'type': ['object', 'null']},
                    'posting_group_review': {'type': ['object', 'null']}, 'total_review': {'type': ['object', 'null']},
                    'purchase_destination': {'type': 'string'}, 'posting_date_confirmed': {'type': 'boolean'}},
                    'additionalProperties': False}}, ('id', 'version', 'changes')),
        write=True, effects=('native_document_revision', 'invalidate_review'), risk='high'),
    operation('fiscal.documents.review', 'Conferir a revisão de um documento fiscal', ('fiscal.documents:edit',),
        schema({'id': {'type': 'integer', 'minimum': 1}, 'version': {'type': 'integer', 'minimum': 1}}, ('id', 'version')),
        write=True, effects=('native_document_review',), risk='medium'),
    operation('fiscal.documents.book', 'Escriturar documento já conferido', ('fiscal.documents:book',),
        schema({'id': {'type': 'integer', 'minimum': 1}, 'version': {'type': 'integer', 'minimum': 1}}, ('id', 'version')),
        write=True, effects=('native_fiscal_bookkeeping',), risk='high'),
    operation('fiscal.books.generate', 'Gerar livro fiscal nativo da competência', ('fiscal.reports:export',),
        schema({'kind': {'type': 'string', 'enum': ['fiscal-entries', 'fiscal-outputs']},
                'model': {'type': 'string', 'enum': ['reference-entries-p1a-v1', 'reference-outputs-p2a-v1']}}, ('kind', 'model')),
        source='app/report_models.py'),
    operation('accounting.journals.list', 'Consultar lançamentos contábeis da competência', ('accounting.journals:read',), PAGE, module='accounting'),
    operation('financial.titles.list', 'Consultar títulos financeiros emitidos na competência', ('financial.titles:read',), PAGE, module='financial'),
)

OPS += assistant_native.operations(operation)


class BorrowedDatabase:
    """Same-thread transaction composition without changing the manual database path."""
    def __init__(self, original, connection):
        self.original, self.connection = original, connection
    def __getattr__(self, name): return getattr(self.original, name)
    @contextmanager
    def read(self, snapshot=False): yield self.connection
    @contextmanager
    def transaction(self):
        validate_context(self.connection)
        yield self.connection


class Runtime:
    def __init__(self, core):
        self.core = core
        self.lock = threading.Lock()
        self._store = None
        self.native_revision = fingerprint({p.name: digest(p.read_bytes()) for p in sorted(Path(__file__).parent.glob('*.py'))})
    def state(self):
        with self.lock:
            if self._store is None:
                from ._assistant_vendor.argws_assistant.integrity import verify
                self.artifact = verify()
                store = Store(self.core.db.data_dir / 'assistant', 'escriture')
                self.cipher = local_cipher(store.root)
                self.vault = Vault(store, self.cipher)
                from ._assistant_vendor.argws_assistant.gateway_client import configured_ai
                self.ai = configured_ai(store)
                self._store = store
        return self._store
    def resolve(self, binding): return Host(self, binding)
    def worker_state(self): return self.state(), self.resolve


class Host:
    def __init__(self, runtime, binding):
        self.runtime, self.core, self.session = runtime, runtime.core, binding['session']
        self.expected = binding.get('context')
        self.navigation = binding.get('navigation')
        self.store = runtime.state()
        self.ai = runtime.ai
        from ._assistant_vendor.argws_assistant import __version__ as sdk_version
        self.artifact_version = sdk_version
        self.manifest = Manifest('escriture', __version__, '2.0.0', OPS,
            sources=({'title': 'Serviços nativos do pacote Escriture', 'path': 'app/core.py', 'version': runtime.native_revision},
                     {'title': 'Livros fiscais e limitações dos modelos', 'path': 'app/report_models.py', 'version': 'native-package'}))

    def binding(self): return {'session': self.session, 'context': self.expected, 'navigation': self.navigation}

    def can_configure_ai(self, context):
        self.authorize(context, None)
        with self.core.db.read(snapshot=True) as conn:
            _, user, _ = self.identity(conn)
        return user['role'] == 'admin'

    def knowledge(self, context, query):
        self.authorize(context, None)
        from .assistant_knowledge import DOCUMENTS
        from ._assistant_vendor.argws_assistant.chat import search_documents
        return search_documents([item for item in DOCUMENTS if context.business['module'] in item['modules'] or 'all' in item['modules']], query)

    def identity(self, conn):
        row = conn.execute('''SELECT s.*,u.username,u.role,u.active FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at>?''', (self.session, time.time())).fetchone()
        if not row or not row['active'] or not row['active_company_id']:
            raise Fault('unauthenticated', 'Entre novamente e ative uma empresa.', 401)
        if self.navigation and self.navigation['session_period'] != row['period']:
            raise Fault('stale_context', 'A competência de navegação mudou. Reabra a conversa.', 409)
        cid = row['active_company_id']
        require(conn, row['user_id'], cid)
        from .reception_configuration import preferences
        company = company_row(conn, cid)
        environments = preferences(conn, cid)
        # Fingerprint the native ACL rows once, instead of reevaluating every
        # catalog permission for every visibility check. Actual effects still
        # call require() at preparation, approval, queue and transaction time.
        permissions = []
        if row['role'] != 'admin':
            uid = row['user_id']
            queries = (
                ('SELECT routine,action,effect FROM user_permissions WHERE user_id=? AND company_id=? ORDER BY routine,action,effect', (uid,cid)),
                ('SELECT effect FROM user_company_access WHERE user_id=? AND company_id=? ORDER BY effect', (uid,cid)),
                ('SELECT company_id FROM user_companies WHERE user_id=? AND company_id=?', (uid,cid)),
                ('SELECT g.id,g.active FROM access_groups g JOIN group_users u ON u.group_id=g.id WHERE u.user_id=? ORDER BY g.id', (uid,)),
                ('SELECT c.group_id FROM group_companies c JOIN group_users u ON u.group_id=c.group_id WHERE u.user_id=? AND c.company_id=? ORDER BY c.group_id', (uid,cid)),
                ('SELECT p.group_id,p.routine,p.action,p.effect FROM group_permissions p JOIN group_users u ON u.group_id=p.group_id WHERE u.user_id=? AND p.company_id=? ORDER BY p.group_id,p.routine,p.action,p.effect', (uid,cid)),
            )
            permissions = [[dict(entry) for entry in conn.execute(sql, values)] for sql, values in queries]
        context = Context('escriture', self.store.installation, str(row['user_id']),
            {'company': str(cid), 'branch': company['tax_id'], 'period': self.navigation['period'] if self.navigation else row['period'], 'module': row['module'],
             'environment': environments['nfe_environment'], 'nfse_environment': environments['nfse_environment']},
            fingerprint([row['role'], self.session, permissions]))
        return context, dict(row), permissions

    def authorize(self, context, operation, arguments=None, conn=None):
        if conn is None:
            with self.core.db.read(snapshot=True) as db:
                return self.authorize(context, operation, arguments, db)
        live, user, permissions = self.identity(conn)
        if live.data() != context.data():
            raise Fault('stale_context', 'A empresa, competência, sessão ou permissão mudou.', 403)
        if operation:
            try:
                if operation.id == assistant_native.CREATE_COMPANY:
                    require(conn, int(context.principal), None, admin=True)
                resolve_target(conn, context, arguments, operation.permissions)
            except DomainError as exc:
                raise Fault(exc.code, exc.detail, exc.status) from None
        return live

    def can_view(self, context, operation_id):
        try:
            self.authorize(context, self.manifest.operation(operation_id) if operation_id else None)
            return True
        except (Fault, DomainError): return False

    def native(self, conn):
        core = copy.copy(self.core)
        core.db = BorrowedDatabase(self.core.db, conn)
        return core

    def _parsed(self, context, attachment, conn, owner_context=None):
        from .importers import parse_file
        from .import_scope import classify
        from .service_register import establishments
        cid = int(context.business['company'])
        row = self.store.get(owner_context or context, 'attachment', attachment)
        if row['kind'] != 'xml':
            raise Fault('xml_required', 'PDFs e imagens são evidências. Anexe o XML fiscal para escriturar.', 422)
        raw, _, name = self.runtime.vault.read(owner_context or context, attachment)
        company = company_row(conn, cid)
        result = parse_file(name, raw, company | {'import_options': {}, 'service_targets': establishments(conn, cid)})
        for key in ('documents', 'transactions', 'issues', 'sources'): result.setdefault(key, [])
        result = classify(conn, cid, result, context.business['period'][:4])
        result['can_confirm'] = not any(x.get('severity') == 'error' for x in result['issues'])
        # An attachment from another competence/environment cannot be silently posted.
        for doc in result['documents']:
            if doc.get('establishment_id') != establishments(conn, cid).get(context.business['branch']):
                raise Fault('branch_unavailable', 'O documento pertence a uma filial. Selecione e revise pelo fluxo nativo de estabelecimentos; este adaptador cobre a matriz.', 422)
            if not context.business['period'].endswith('-free') and doc.get('posting_date', '')[:7] != context.business['period']:
                doc['_eligibility'] = {'status': 'outside_period', 'reason': 'Revise a competência de escrituração.'}
            service = str(doc.get('model', '')).upper() in {'NFSE', 'NFS-E'}
            environments = {'1': 'production', '2': 'restricted_production' if service else 'homologation'}
            expected = context.business['nfse_environment' if service else 'environment']
            doc['assistant_environment_match'] = environments.get(str(doc.get('environment'))) == expected
        return row, raw, result

    def _book_preview(self, context, args, conn, owner_context=None):
        cid = int(context.business['company'])
        core = self.native(conn)
        items = []
        for item in args['items']:
            row, _, parsed = self._parsed(context, item['attachment_id'], conn, owner_context)
            batch = {'parsed_json': pack(parsed), 'period': context.business['period'], 'preview_hash': fingerprint(parsed)}
            options = {k: v for k, v in item.items() if k != 'attachment_id'}
            prepared = core._prepare_fiscal_import(conn, cid, batch, options)
            selected = set(item['selected'])
            documents = [doc for doc in prepared['documents'] if doc['_selection'] in selected]
            if len(documents) != len(selected) or not parsed['can_confirm']:
                raise Fault('invalid_selection', 'Lote inválido ou seleção incompatível. Confira os itens.', 422)
            for doc in documents:
                if doc['posting_date'][:7] != context.business['period'] or not doc['assistant_environment_match']:
                    raise Fault('stale_context', 'Documento fora da competência ou ambiente ativos.', 409)
                if not doc['import_posting']['eligible']:
                    raise Fault('fiscal_pending', doc['import_posting']['reason'], 409)
            existing = core._fiscal_import_index(conn, cid, documents)
            duplicates = []
            for doc in documents:
                found = core._existing_fiscal_import(conn, cid, doc, existing)
                if found: duplicates.append({'id': found['id'], 'version': found.get('version'), 'status': found['status']})
            items.append({'attachment_id': row['id'], 'name': row['name'], 'sha256': row['sha256'],
                'posting_hash': prepared['posting_hash'], 'documents': documents, 'duplicates': duplicates})
        return {'state': fingerprint(items), 'summary': {'context': context.business, 'items': items,
            'effects': ['Importar e escriturar somente os documentos selecionados'],
            'financial_effects': False, 'external_effects': False}}

    def prepare(self, context, operation, arguments):
        try:
            with self.core.db.read(snapshot=True) as conn:
                self.authorize(context, operation, arguments, conn)
                return self._preview(context, operation, arguments, conn)
        except DomainError as exc: raise Fault(exc.code, exc.detail, exc.status) from None

    def _preview_native(self, context, operation, args, conn, owner_context):
        cid = int(context.business['company'])
        if operation.id in assistant_native.READS or operation.id in assistant_native.COMMANDS:
            return assistant_native.preview(self.native(conn), conn, context, operation, args)
        if operation.id == 'fiscal.attachments.book': return self._book_preview(context, args, conn, owner_context)
        if operation.id in {'fiscal.documents.correct', 'fiscal.documents.review', 'fiscal.documents.book'}:
            old = self.native(conn)._document(conn, cid, args['id'])
            from .service_register import establishments
            if old.get('establishment_id') != establishments(conn, cid).get(context.business['branch']):
                raise Fault('branch_unavailable', 'Documento de filial: utilize o fluxo nativo de estabelecimentos.', 422)
            if old['period'] != context.business['period'] or old['version'] != args['version']:
                raise Fault('native_conflict', 'Documento fora da competência ou versão desatualizada.')
            changes = args.get('changes', {})
            if changes.get('posting_date', old['posting_date'])[:7] != context.business['period']:
                raise Fault('stale_context', 'Correção altera a competência. Use o rito nativo de transferência.')
            return {'state': fingerprint(old), 'summary': {'before': old, 'after': old | changes,
                'effects': operation.effects, 'review_invalidated': operation.id.endswith('correct')}}
        return {'state': fingerprint(context.business), 'summary': {'context': context.business, 'filters': args,
            'action': operation.title, 'effects': operation.effects}}

    def _destinations(self, context, operation, args, conn):
        target = resolve_target(conn, context, args, operation.permissions)
        selected = target.periods[:1] if operation.id.startswith('fiscal.inbox.') or operation.id == 'fiscal.year.book' else target.periods
        native_periods = assistant_native.select_periods(operation, target, args, context)
        if native_periods is not None:
            selected = native_periods
            if operation.id in assistant_native.COMMANDS and (args.get('date') or args.get('issue_date')):
                target = replace(target, periods=tuple(selected))
        if operation.id in {'fiscal.documents.correct', 'fiscal.documents.review', 'fiscal.documents.book'}:
            doc = self.native(conn)._document(conn, target.company, args['id'])
            if doc['period'] not in selected:
                raise Fault('document_outside_period', 'O documento não pertence ao intervalo solicitado.', 422)
            selected = (doc['period'],)
        if operation.id == 'fiscal.attachments.book' and len(selected) != 1:
            raise Fault('period_required', 'Selecione a competência da prévia de anexos; o acervo sincronizado aceita intervalos.', 422)
        return target, [replace(context, business=dict(context.business, company=str(target.company),
            branch=target.branch, period=month, module=operation.module,
            environment=target.environment, nfse_environment=target.nfse_environment)) for month in selected]

    def _preview(self, context, operation, args, conn):
        target, destinations = self._destinations(context, operation, args, conn)
        if operation.id == 'fiscal.year.book':
            from .assistant_year import collect
            return collect(self.native(conn), conn, target, args, int(context.principal))[0]
        if operation.id == 'fiscal.inbox.book':
            from .assistant_inbox import prepare
            return prepare(self.native(conn), conn, target, args, int(context.principal))[0]
        previews = [self._preview_native(destination, operation, args, conn, context) for destination in destinations]
        if operation.id == assistant_native.CREATE_COMPANY:
            return previews[0]
        summary = {'target': target.public(), 'effects': operation.effects}
        if len(previews) == 1:
            summary.update(previews[0]['summary'])
        else:
            summary['periods'] = [{'period': dest.business['period'], **item['summary']}
                                 for dest, item in zip(destinations, previews)]
        return {'state': fingerprint([target.public(), previews]), 'summary': summary}

    def receipt(self, context, execution_id):
        self.authorize(context, None)
        with self.core.db.read() as conn:
            row = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                (int(context.business['company']), 'assistant-v2:'+context.scope, execution_id)).fetchone()
            return json.loads(self.runtime.cipher.decrypt(json.loads(row['result_json'])['sealed'].encode())) if row else None

    def execute_atomically(self, context, operation, args, execution_id, preview, approval):
        origin_cid = int(context.business['company'])
        with self.core.db.read(snapshot=True) as conn:
            target, _ = self._destinations(context, operation, args, conn)
            _, session, _ = self.identity(conn)
        cid = target.company
        routine, action = operation.permissions[0].split(':')
        token = request_context.set({'token_hash': self.session, 'user_id': int(context.principal),
            'company_id': origin_cid, 'permission_company_id': cid, 'period': session['period'], 'module': context.business['module'],
            'routine': routine, 'action': action, 'write': operation.mode == 'write', 'privileged': False})
        try:
            with self.core.db.transaction() as conn:
                self.authorize(context, operation, args, conn)
                prior = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                    (origin_cid, 'assistant-v2:'+context.scope, execution_id)).fetchone()
                if prior: return json.loads(self.runtime.cipher.decrypt(json.loads(prior['result_json'])['sealed'].encode()))
                if fingerprint(self._preview(context, operation, args, conn)) != fingerprint(preview):
                    raise Fault('native_conflict', 'Os dados mudaram depois da aprovação. Revise a prévia.')
                core = self.native(conn)
                user = conn.execute('SELECT username FROM users WHERE id=?', (int(context.principal),)).fetchone()
                actor = user['username']
                target, destinations = self._destinations(context, operation, args, conn)
                results = [self._execute_native(dest, operation, args, core, conn, actor, approval, context, execution_id)
                           for dest in destinations]
                result = results[0] if len(results) == 1 else {'periods': [
                    {'period': dest.business['period'], 'result': item} for dest, item in zip(destinations, results)]}
                if operation.id != assistant_native.CREATE_COMPANY:
                    result.setdefault('target', target.public())
                sealed = self.runtime.cipher.encrypt(pack(result).encode()).decode()
                conn.execute('INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)',
                    (origin_cid, 'assistant-v2:'+context.scope, execution_id, fingerprint(args), pack({'sealed': sealed}), now()))
                audit(conn, cid, actor, 'assistant-executed', 'assistant-operation', execution_id,
                    {'operation': operation.id, 'context_hash': context.scope, 'approved_by': context.principal if approval else None,
                     'preview_hash': approval['preview_hash'] if approval else None, 'target': target.public(), 'core_version': self.artifact_version})
                return result
        except DomainError as exc: raise Fault(exc.code, exc.detail, exc.status) from None
        finally: request_context.reset(token)

    def _execute_native(self, context, operation, args, core, conn, actor, approval, owner_context, execution_id):
        cid = int(context.business['company'])
        if operation.id in assistant_native.READS or operation.id in assistant_native.COMMANDS:
            return assistant_native.execute(core, conn, context, operation, args, actor, approval, execution_id)
        if operation.id == 'fiscal.year.book':
            from .assistant_year import execute
            target = resolve_target(conn, owner_context, args, operation.permissions)
            return execute(core, conn, target, args, int(context.principal), actor, approval)
        if operation.id.startswith('fiscal.inbox.'):
            from .assistant_inbox import sources, execute
            target = resolve_target(conn, owner_context, args, operation.permissions)
            return sources(conn, target, args) if operation.id.endswith('.list') else execute(core, conn, target, args, int(context.principal), actor, approval)
        if operation.id == 'fiscal.attachments.book':
            results = []
            for item in args['items']:
                row, raw, _ = self._parsed(context, item['attachment_id'], conn, owner_context)
                batch = core.preview_import(cid, {'filename': row['name'], 'period': context.business['period'],
                    'content_base64': base64.b64encode(raw).decode()}, actor)
                options = {k: v for k, v in item.items() if k != 'attachment_id'}
                proposed = core.fiscal_posting_preview(cid, batch['id'], options)
                result = core.confirm_import(cid, batch['id'], options | {'preview_hash': batch['preview_hash'],
                    'posting_hash': proposed['posting_hash'], 'posting_mode': 'book', 'posting_reason': approval['reason']}, actor)
                results.append({'attachment_id': item['attachment_id'], 'result': result})
            result = {'items': results, 'native': True}
        elif operation.id == 'fiscal.documents.correct':
            result = {'document': core.update_document(cid, args['id'], args['changes'] | {'version': args['version'], 'reason': approval['reason']}, actor)}
        elif operation.id in {'fiscal.documents.book', 'fiscal.documents.review'}:
            method = core.book_document if operation.id.endswith('book') else core.review_document
            result = {'document': method(cid, args['id'], {'version': args['version'], 'reason': approval['reason']}, actor)}
        elif operation.id == 'fiscal.documents.list':
            from .service_register import establishments
            unit = establishments(conn, cid).get(context.business['branch'])
            result = {'items': [item for item in core.documents(cid, context.business['period']) if item.get('establishment_id') == unit]}
        elif operation.id == 'accounting.journals.list': result = {'items': core.journals(cid, context.business['period'])}
        elif operation.id == 'financial.titles.list': result = {'items': [item for item in core.titles(cid) if item['issue_date'][:7] == context.business['period']]}
        elif operation.id == 'fiscal.books.generate': result = self._book(context, core, args, owner_context)
        else: raise Fault('operation_unavailable', 'Operação sem execução nativa.', 404)
        if operation.id.endswith('.list'):
            page, size = args.get('page', 1), args.get('page_size', 25)
            rows = result['items']
            result = {'items': rows[(page-1)*size:page*size], 'total': len(rows), 'page': page,
                      'page_size': size, 'has_more': page*size < len(rows), 'period': context.business['period']}
        return result

    def _book(self, context, core, args, owner_context):
        from .report_models import CATALOG, report_model_pdf
        cid = int(context.business['company'])
        selected = next((x for x in CATALOG if x['id'] == args['model'] and x['kind'] == args['kind'] and x.get('supported', True)), None)
        if not selected: raise Fault('invalid_model', 'Modelo incompatível com o livro.', 422)
        month = context.business['period']
        # The native report has no branch filter in this binding. Do not present
        # a combined-company book as the active matrix's private context.
        from .service_register import establishments
        with core.db.read() as conn:
            unit = establishments(conn, cid).get(context.business['branch'])
        if any(doc.get('establishment_id') != unit for doc in core.documents(cid, month)):
            raise Fault('branch_report_unavailable', 'A competência possui documentos de filiais. Gere o livro com a seleção oficial de estabelecimentos no módulo nativo.', 422)
        start, end = month+'-01', month+'-'+str(calendar.monthrange(int(month[:4]), int(month[5:]))[1])
        report = core.fiscal_report(cid, args['kind'], start, end, '', 'booked', '', '', '')
        report['model'] = args['model']
        content, _ = report_model_pdf(report, args['model'], 1, False)
        title = ('Livro de entradas' if args['kind'] == 'fiscal-entries' else 'Livro de saídas')+' · '+month[5:]+'/'+month[:4]
        metadata = {'title': title, 'filters': {'start': start, 'end': end, 'status': 'booked', 'kind': args['kind']},
            'model': selected, 'version': fingerprint(report), 'native': True, 'arguments': args}
        artifact = self.runtime.vault.put(owner_context, content, name=('livro-entradas-' if args['kind'] == 'fiscal-entries' else 'livro-saidas-')+month+'.pdf', kind='pdf',
            conversation=Engine(self.store, self).conversation(owner_context)['id'], object_kind='artifact',
            operation='fiscal.books.generate', metadata=metadata)
        return {'artifact': artifact, 'download': f'/api/companies/{owner_context.business["company"]}/assistant/v2/artifacts/{artifact["id"]}/download',
            'native_report': {key: report[key] for key in ('kind', 'company_id', 'start', 'end', 'totals', 'scope_note', 'model') if key in report},
            'row_count': len(report.get('rows', [])), 'limitations': selected.get('limitations', '')}

    def attach(self, context, item):
        self.authorize(context, self.manifest.operation('fiscal.attachments.book'))
        if item.kind in {'png', 'jpeg', 'webp'}:
            from PIL import Image
            from io import BytesIO
            try:
                with Image.open(BytesIO(item.content)) as picture:
                    if picture.width * picture.height > 30_000_000: raise ValueError()
                    picture.verify()
            except Exception: raise Fault('invalid_image', 'Imagem inválida ou acima do limite.', 422) from None
        return self.runtime.vault.put(context, item.content, name=item.name, kind=item.kind,
            conversation=Engine(self.store, self).conversation(context)['id'])

    def authorize_attachments(self, context):
        self.authorize(context, self.manifest.operation('fiscal.attachments.book'))

    def analyze(self, context, ids):
        self.authorize(context, self.manifest.operation('fiscal.attachments.book'))
        results, drafts = [], {}
        with self.core.db.read(snapshot=True) as conn:
            for ident in ids:
                try:
                    row, _, parsed = self._parsed(context, ident, conn)
                    core = self.native(conn)
                    index = core._fiscal_import_index(conn, int(context.business['company']), parsed['documents'])
                    for doc in parsed['documents']:
                        duplicate = core._existing_fiscal_import(conn, int(context.business['company']), doc, index)
                        doc['duplicate_document_id'] = duplicate['id'] if duplicate else None
                    result = {'attachment_id': ident, 'name': row['name'], 'analysis': parsed, 'executed': False}
                    results.append(result)
                    if parsed['documents'] and parsed['can_confirm']:
                        grouped = {}
                        for doc in parsed['documents']:
                            month = doc['posting_date'][:7]
                            if context.business['period'].endswith('-free') or month == context.business['period']:
                                grouped.setdefault(month, []).append(doc)
                        for month, documents in grouped.items():
                            drafts.setdefault(month, []).append({'attachment_id': ident, 'selected': [d['_selection'] for d in documents],
                                'document_overrides': {d['_selection']: {'posting_date': d['posting_date'],
                                    'posting_date_confirmed': True, 'cfop': d.get('cfop', '')} for d in documents}})
                except (Fault, DomainError) as exc:
                    results.append({'attachment_id': ident, 'error': {'code': exc.code, 'detail': exc.detail}, 'executed': False})
        return {'items': results, 'executed': False, 'drafts': ([{'operation': 'fiscal.attachments.book',
            'title': 'Revisar documentos selecionados'+(' · '+month if len(drafts)>1 else ''),
            'arguments': {'items': items, 'scope': {'period': month}}} for month, items in sorted(drafts.items())] if drafts else [])}

    def download(self, context, ident, kind):
        self.authorize(context, self.manifest.operation('fiscal.books.generate' if kind == 'artifact' else 'fiscal.attachments.book'))
        row = self.store.get(context, kind, ident)
        if row.get('arguments'):
            self.authorize(context, self.manifest.operation(row['operation']), row['arguments'])
        return self.runtime.vault.read(context, ident, kind)

    def delete_conversation(self, context, ident, revision):
        self.authorize(context, None)
        self.runtime.vault.delete_conversation(context, ident, revision)


def register(app, core):
    from ._assistant_vendor.argws_assistant.http import install
    runtime = Runtime(core)
    app.state.assistant_operator = runtime
    def ai_administrator(request):
        # Middleware authenticates, checks native admin and CSRF on every request.
        session = core.session(request.state.token, include_permissions=False)
        if not session['authenticated'] or session['user']['role'] != 'admin':
            raise Fault('forbidden', 'Somente a administração pode configurar a IA.', 403)
        runtime.state()
        return runtime.ai
    @app.get('/api/system/assistant/settings')
    def ai_settings(request: Request):
        return ai_administrator(request).settings()
    @app.put('/api/system/assistant/settings')
    def ai_configure(data: dict, request: Request):
        return ai_administrator(request).configure(data)
    @app.post('/api/system/assistant/models')
    def ai_models(data: dict, request: Request):
        return JSONResponse(ai_administrator(request).models(data), headers={'Cache-Control': 'no-store'})
    def resolve(request):
        cid = int(request.path_params['cid'])
        host = Host(runtime, {'session': digest(request.state.token.encode())})
        with core.db.read(snapshot=True) as conn:
            context, _, _ = host.identity(conn)
        if cid != int(context.business['company']) or request.headers.get('X-Assistant-Period') != context.business['period']:
            raise Fault('stale_context', 'Abra novamente o assistente na empresa e competência ativas.', 409)
        selection = request.headers.get('X-Assistant-Selection')
        if selection is not None:
            year = context.business['period'][:4]
            if selection != 'free' and not re.fullmatch(re.escape(year)+r'-(0[1-9]|1[0-2])', selection):
                raise Fault('invalid_selection', 'Seleção de competência inválida para o exercício ativo.', 422)
            host.navigation = {'session_period': context.business['period'], 'period': year+'-free' if selection == 'free' else selection}
            with core.db.read(snapshot=True) as conn:
                context, _, _ = host.identity(conn)
        host.expected = context.data()
        return Engine(runtime.state(), host), context
    app.state.assistant_operator_worker = install(app, PREFIX, resolve, runtime.worker_state)
