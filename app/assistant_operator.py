"""Embedded operator: private preparation, native fiscal services and atomic receipts.

Business writes always use BusinessCore. This adapter owns no parallel ledger.
"""
from __future__ import annotations
import base64
import calendar
from contextlib import contextmanager
import copy
import json
import threading
import time
from pathlib import Path
from fastapi import Request

from ._assistant_vendor.argws_assistant.contracts import Context, Fault, Manifest, Operation, fingerprint
from ._assistant_vendor.argws_assistant.engine import Engine
from ._assistant_vendor.argws_assistant.store import Store
from ._assistant_vendor.argws_assistant.vault import Vault, local_cipher
from . import __version__
from .core import DomainError, company_row, digest, pack, now, audit
from .db import request_context, validate_context
from .permissions import require, decision

PREFIX = '/api/companies/{cid}/assistant/v2'
EMPTY = {'type': 'object', 'properties': {}, 'additionalProperties': False}


def schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def operation(ident, title, permissions, inputs=EMPTY, *, write=False, effects=(), risk='low', source='app/core.py', module='fiscal'):
    return Operation(ident, module, title, title, inputs, {'type': 'object'}, tuple(permissions),
        ('company', 'branch', 'period', 'environment', 'module'), risk, tuple(effects),
        mode='write' if write else 'read', approval='explicit' if write else 'none',
        source={'path': source, 'version': 'native-package'}, reversal='native_versioned_correction',
        idempotency='native_transaction' if write else 'read_only')


ITEM = schema({'attachment_id': {'type': 'string', 'format': 'uuid'},
    'selected': {'type': 'array', 'minItems': 1, 'maxItems': 500, 'uniqueItems': True, 'items': {'type': 'string', 'pattern': '^documents:[0-9]+$'}},
    'document_overrides': {'type': 'object'}, 'cfop_mappings': {'type': 'object'},
    'purchase_destination': {'type': 'string', 'maxLength': 80}, 'total_review': {'type': 'object'}}, ('attachment_id', 'selected'))
PAGE = schema({'page': {'type': 'integer', 'minimum': 1, 'default': 1},
               'page_size': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 25}})
OPS = (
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
        self.store = runtime.state()
        self.ai = runtime.ai
        self.manifest = Manifest('escriture', __version__, '2.0.0', OPS,
            sources=({'title': 'Serviços nativos do pacote Escriture', 'path': 'app/core.py', 'version': runtime.native_revision},
                     {'title': 'Livros fiscais e limitações dos modelos', 'path': 'app/report_models.py', 'version': 'native-package'}))

    def binding(self): return {'session': self.session, 'context': self.expected}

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
        cid = row['active_company_id']
        from .reception_configuration import preferences
        company = company_row(conn, cid)
        environments = preferences(conn, cid)
        permissions = {p: decision(conn, row['user_id'], cid, *p.split(':'))['allowed'] for op in OPS for p in op.permissions}
        context = Context('escriture', self.store.installation, str(row['user_id']),
            {'company': str(cid), 'branch': company['tax_id'], 'period': row['period'], 'module': row['module'],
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
            if operation.module != live.business['module']:
                raise Fault('stale_context', 'Ative o módulo correspondente antes de continuar.', 403)
            for permission in operation.permissions:
                require(conn, user['user_id'], int(live.business['company']), *permission.split(':'))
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

    def _parsed(self, context, attachment, conn):
        from .importers import parse_file
        from .import_scope import classify
        from .service_register import establishments
        cid = int(context.business['company'])
        row = self.store.get(context, 'attachment', attachment)
        if row['kind'] != 'xml':
            raise Fault('xml_required', 'PDFs e imagens são evidências. Anexe o XML fiscal para escriturar.', 422)
        raw, _, name = self.runtime.vault.read(context, attachment)
        company = company_row(conn, cid)
        result = parse_file(name, raw, company | {'import_options': {}, 'service_targets': establishments(conn, cid)})
        for key in ('documents', 'transactions', 'issues', 'sources'): result.setdefault(key, [])
        result = classify(conn, cid, result, context.business['period'][:4])
        result['can_confirm'] = not any(x.get('severity') == 'error' for x in result['issues'])
        # An attachment from another competence/environment cannot be silently posted.
        for doc in result['documents']:
            if doc.get('establishment_id') != establishments(conn, cid).get(context.business['branch']):
                raise Fault('branch_unavailable', 'O documento pertence a uma filial. Selecione e revise pelo fluxo nativo de estabelecimentos; este adaptador cobre a matriz.', 422)
            if doc.get('posting_date', '')[:7] != context.business['period']:
                doc['_eligibility'] = {'status': 'outside_period', 'reason': 'Revise a competência de escrituração.'}
            service = str(doc.get('model', '')).upper() in {'NFSE', 'NFS-E'}
            environments = {'1': 'production', '2': 'restricted_production' if service else 'homologation'}
            expected = context.business['nfse_environment' if service else 'environment']
            doc['assistant_environment_match'] = environments.get(str(doc.get('environment'))) == expected
        return row, raw, result

    def _book_preview(self, context, args, conn):
        cid = int(context.business['company'])
        core = self.native(conn)
        items = []
        for item in args['items']:
            row, _, parsed = self._parsed(context, item['attachment_id'], conn)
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

    def _preview(self, context, operation, args, conn):
        cid = int(context.business['company'])
        if operation.id == 'fiscal.attachments.book': return self._book_preview(context, args, conn)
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

    def receipt(self, context, execution_id):
        self.authorize(context, None)
        with self.core.db.read() as conn:
            row = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                (int(context.business['company']), 'assistant-v2:'+context.scope, execution_id)).fetchone()
            return json.loads(self.runtime.cipher.decrypt(json.loads(row['result_json'])['sealed'].encode())) if row else None

    def execute_atomically(self, context, operation, args, execution_id, preview, approval):
        cid = int(context.business['company'])
        routine, action = operation.permissions[0].split(':')
        token = request_context.set({'token_hash': self.session, 'user_id': int(context.principal),
            'company_id': cid, 'permission_company_id': cid, 'period': context.business['period'], 'module': context.business['module'],
            'routine': routine, 'action': action, 'write': operation.mode == 'write', 'privileged': False})
        try:
            with self.core.db.transaction() as conn:
                self.authorize(context, operation, args, conn)
                prior = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                    (cid, 'assistant-v2:'+context.scope, execution_id)).fetchone()
                if prior: return json.loads(self.runtime.cipher.decrypt(json.loads(prior['result_json'])['sealed'].encode()))
                if fingerprint(self._preview(context, operation, args, conn)) != fingerprint(preview):
                    raise Fault('native_conflict', 'Os dados mudaram depois da aprovação. Revise a prévia.')
                core = self.native(conn)
                user = conn.execute('SELECT username FROM users WHERE id=?', (int(context.principal),)).fetchone()
                actor = user['username']
                if operation.id == 'fiscal.attachments.book':
                    results = []
                    for item in args['items']:
                        row, raw, _ = self._parsed(context, item['attachment_id'], conn)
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
                elif operation.id == 'fiscal.books.generate': result = self._book(context, core, args)
                else: raise Fault('operation_unavailable', 'Operação sem execução nativa.', 404)
                if operation.id.endswith('.list'):
                    page, size = args.get('page', 1), args.get('page_size', 25)
                    rows = result['items']
                    result = {'items': rows[(page-1)*size:page*size], 'total': len(rows), 'page': page,
                              'page_size': size, 'has_more': page*size < len(rows), 'period': context.business['period']}
                sealed = self.runtime.cipher.encrypt(pack(result).encode()).decode()
                conn.execute('INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)',
                    (cid, 'assistant-v2:'+context.scope, execution_id, fingerprint(args), pack({'sealed': sealed}), now()))
                audit(conn, cid, actor, 'assistant-executed', 'assistant-operation', execution_id,
                    {'operation': operation.id, 'context_hash': context.scope, 'approved_by': context.principal if approval else None,
                     'preview_hash': approval['preview_hash'] if approval else None, 'core_version': '0.3.0'})
                return result
        except DomainError as exc: raise Fault(exc.code, exc.detail, exc.status) from None
        finally: request_context.reset(token)

    def _book(self, context, core, args):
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
        metadata = {'filters': {'start': start, 'end': end, 'status': 'booked', 'kind': args['kind']},
            'model': selected, 'version': fingerprint(report), 'native': True}
        artifact = self.runtime.vault.put(context, content, name=args['kind']+'-'+month+'.pdf', kind='pdf',
            conversation=Engine(self.store, self).conversation(context)['id'], object_kind='artifact',
            operation='fiscal.books.generate', metadata=metadata)
        return {'artifact': artifact, 'download': f'/api/companies/{cid}/assistant/v2/artifacts/{artifact["id"]}/download',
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
        results, drafts = [], []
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
                        drafts.append({'attachment_id': ident, 'selected': [d['_selection'] for d in parsed['documents']],
                            'document_overrides': {d['_selection']: {'posting_date': d['posting_date'],
                                'posting_date_confirmed': False, 'cfop': d.get('cfop', '')} for d in parsed['documents']}})
                except (Fault, DomainError) as exc:
                    results.append({'attachment_id': ident, 'error': {'code': exc.code, 'detail': exc.detail}, 'executed': False})
        return {'items': results, 'executed': False, 'drafts': ([{'operation': 'fiscal.attachments.book',
            'title': 'Revisar documentos selecionados', 'arguments': {'items': drafts}}] if drafts else [])}

    def download(self, context, ident, kind):
        self.authorize(context, self.manifest.operation('fiscal.books.generate' if kind == 'artifact' else 'fiscal.attachments.book'))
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
    def resolve(request):
        cid = int(request.path_params['cid'])
        host = Host(runtime, {'session': digest(request.state.token.encode())})
        with core.db.read(snapshot=True) as conn:
            context, _, _ = host.identity(conn)
        if cid != int(context.business['company']) or request.headers.get('X-Assistant-Period') != context.business['period']:
            raise Fault('stale_context', 'Abra novamente o assistente na empresa e competência ativas.', 409)
        host.expected = context.data()
        return Engine(runtime.state(), host), context
    app.state.assistant_operator_worker = install(app, PREFIX, resolve, runtime.worker_state)
