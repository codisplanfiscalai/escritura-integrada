"""Native acceptance with fictitious companies/XMLs. No paid inference or network."""
import json
from pathlib import Path
from uuid import uuid4
import unittest

from app import intake
from app.assisted_store import BETA
from app._assistant_vendor.argws_assistant.engine import Engine
from tests import test_assistant_operator as fixture


class WorkflowTests(unittest.TestCase):
    setUp = fixture.OperatorTests.setUp
    tearDown = fixture.OperatorTests.tearDown
    create_company = fixture.OperatorTests.create_company
    activate = fixture.OperatorTests.activate
    scope = fixture.OperatorTests.scope
    endpoint = fixture.OperatorTests.endpoint
    request = fixture.OperatorTests.request
    run_operation = fixture.OperatorTests.run_operation

    def production(self, company):
        with self.core.db.transaction() as conn:
            conn.execute('INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)',
                (company['id'], 'reception-company-preferences-v1', 'defaults', 'fixture',
                 json.dumps({'version': 1, 'nfe_environment': 'production', 'nfse_environment': 'production'}), '2026-01-01'))

    def receive(self, company, month, number=42):
        raw = (Path(__file__).parent/'fixtures/nfe_ficticia.xml').read_bytes()
        raw = raw.replace(b'12345678000195', company['tax_id'].encode()).replace(b'<tpAmb>2', b'<tpAmb>1')
        raw = raw.replace(b'2026-11-', f'2026-{month:02}-'.encode()).replace(b'352611', f'3526{month:02}'.encode())
        raw = raw.replace(b'<nNF>42</nNF>', f'<nNF>{number}</nNF>'.encode()).replace(b'000000042', f'{number:09}'.encode())
        with self.core.db.transaction() as conn:
            key = intake.queue_original(conn, company['id'], 'assistant-fixture', company['tax_id'], BETA, 'NF-Stock', 'nota-ficticia.xml', raw)
        self.assertTrue(intake.process(self.core.db))
        return key

    def approve(self, row):
        return self.request('/operations/'+row['id']+'/approve', {'revision': row['revision'],
            'preview_hash': row['preview_hash'], 'confirmed': True, 'reason': 'Datas e documentos fictícios conferidos'})

    def prepare(self, operation, args):
        return self.request('/operations', {'operation': operation, 'arguments': args, 'client_key': uuid4().hex})

    def test_company_create_and_protected_certificate_form(self):
        import os
        import tempfile
        from unittest.mock import patch
        from test_reception_remote import MATRIX, PASSWORD, make_certificate
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates

        fields = {'code': 'A101', 'name': 'Empresa sintética', 'tax_id': MATRIX, 'regime': 'lucro_real'}
        registered = self.run_operation('system.companies.create', fields, True)
        cid = registered['company_id']
        self.assertEqual(self.a['id'], self.client.get('/api/session').json()['active_company_id'])
        self.assertEqual(MATRIX, registered['tax_id'])
        target = {'scope': {'company': fields['code']}}
        self.assertEqual(cid, self.run_operation('system.companies.certificate', target)['company_id'])
        key, cert = make_certificate()
        pfx = serialize_key_and_certificates(b'fixture', key, cert, None, serialization.BestAvailableEncryption(PASSWORD))
        options = {'version': 0, 'environments': {'nfe_distribution': ['homologation']}, 'allow_adn_procuration': False}
        with tempfile.TemporaryDirectory() as vault, patch.dict(os.environ, {'ESCRITURA_RECEPTION_VAULT_DIR': vault}):
            uploaded = self.client.post(self.scope('/reception-credential', cid),
                files={'certificate': ('teste.p12', pfx)}, data={'password': PASSWORD.decode(), 'options': json.dumps(options)})
            self.assertEqual(200, uploaded.status_code, uploaded.text)
            self.assertEqual(MATRIX, uploaded.json()['holder_cnpj'])
        inspected = self.run_operation('system.companies.certificate', target)
        self.assertIn('Já existe A1', inspected['message'])
        self.assertNotIn(PASSWORD.decode(), self.client.get(self.endpoint('/conversation'),
                         headers={'X-Assistant-Period': '2026-11'}).text)
        duplicate = self.client.post(self.endpoint('/operations'), headers={'X-Assistant-Period': '2026-11'},
            json={'operation': 'system.companies.create', 'arguments': fields, 'client_key': uuid4().hex})
        self.assertEqual(409, duplicate.status_code)
        self.assertEqual('company_exists', duplicate.json()['code'])

    def test_company_creation_keeps_global_admin_requirement(self):
        from fastapi.testclient import TestClient
        self.client.post('/api/users', json={'username':'cadastro', 'password':'Senha-ficticia-reader-123!',
            'role':'custom', 'company_ids':[self.a['id']], 'permissions': [
                {'company_id':self.a['id'], 'routine':'system.companies','action':'edit','effect':'allow'},
                {'company_id':self.a['id'],'routine':'fiscal.documents','action':'read','effect':'allow'}]})
        with TestClient(self.app) as peer:
            session = peer.post('/api/login',json={'username':'cadastro','password':'Senha-ficticia-reader-123!'}).json()
            peer.headers.update({'X-CSRF-Token':session['csrf_token'], 'X-Assistant-Period':'2026-11'})
            self.activate(self.a['id'], client=peer)
            catalog = peer.get(self.endpoint('/catalog'))
            self.assertEqual(200, catalog.status_code, catalog.text)
            self.assertNotIn('system.companies.create', [row['id'] for row in catalog.json()['operations']])

    def test_annual_bookkeeping_continues_past_first_hundred_and_keeps_pending(self):
        from tests.test_core import CoreApiTests
        self.production(self.a)
        for number in range(1, 102):
            self.receive(self.a, 1 if number <= 100 else 12, number)
        mapping = self.client.post(self.scope('/fiscal-import-mappings'), json={
            'direction':'incoming', 'model':'55', 'source_cfop':'5102', 'target_cfop':'1102',
            'valid_from':'2026-01-01', 'valid_to':'', 'reason':'Teste anual', 'responsible':'Teste'})
        self.assertEqual(200, mapping.status_code, mapping.text)
        # October contains one document awaiting separate review and one reviewed.
        for i in range(2):
            doc = self.core.create_document(self.a['id'], CoreApiTests.document(self, f'ANUAL-{i}') |
                {'posting_date':'2026-10-31', 'source_hash':f'ANUAL-{i}'}, 'teste')
            if i:
                self.core.review_document(self.a['id'], doc['id'], {'version':doc['version'],'reason':'Teste'}, 'teste')
        args = {'scope': {'year': '2026', 'company': self.a['code']}}
        result = self.run_operation('fiscal.year.book', args, True)
        self.assertEqual(102, result['documents_booked'])
        by_month = {row['period']: row for row in result['monthly_summary']}
        self.assertEqual(12, len(by_month))
        self.assertEqual(100, by_month['2026-01']['documents_booked'])
        self.assertEqual(1, by_month['2026-12']['documents_booked'])
        self.assertEqual(1, by_month['2026-10']['existing_pending'])
        self.assertEqual(1, result['pending'])
        self.assertFalse(self.prepare('fiscal.year.book', args)['preview']['summary']['can_execute'])
        self.assertFalse(self.core.documents(self.b['id']))

    def test_annual_company_scope_includes_branches_and_allows_single_establishment(self):
        from tests.test_core import CoreApiTests
        from app.core import cnpj_digits
        base = self.a['tax_id'][:8]+'0002'
        branch_cnpj = base + cnpj_digits(base)
        branch = self.core.save_master(self.a['id'], 'establishment',
            {'code':'F02', 'name':'Filial de teste', 'tax_id':branch_cnpj}, 'teste')
        for number, unit in [('M1',None), ('F1',branch['id'])]:
            item = self.core.create_document(self.a['id'], CoreApiTests.document(self, number) |
                {'establishment_id':unit, 'source_hash':number}, 'teste')
            self.core.review_document(self.a['id'],item['id'],{'version':item['version'],'reason':'Teste'},'teste')
        self.production(self.a)
        self.receive(self.a | {'tax_id':branch_cnpj}, 12, 555)
        mapping = self.client.post(self.scope('/fiscal-import-mappings'), json={'direction':'incoming',
            'model':'55','source_cfop':'5102','target_cfop':'1102','valid_from':'2026-01-01',
            'valid_to':'','reason':'Teste de filial','responsible':'Teste'})
        self.assertEqual(200, mapping.status_code, mapping.text)
        whole = {'scope': {'year':'2026'}}
        only_branch = {'scope': {'year':'2026','branch':branch_cnpj}}
        preview = self.prepare('fiscal.year.book', whole)['preview']['summary']
        self.assertEqual({self.a['tax_id'], branch_cnpj}, set(preview['target']['estabelecimentos']))
        self.assertEqual(2, sum(m['existing_eligible'] for m in preview['monthly_summary']))
        result = self.run_operation('fiscal.year.book', only_branch, True)
        self.assertEqual(branch_cnpj, result['target']['branch'])
        self.assertEqual(2, result['documents_booked'])
        december = self.core.documents(self.a['id'], '2026-12')
        self.assertEqual([branch['id']], [d.get('establishment_id') for d in december])
        self.assertEqual(1, self.run_operation('fiscal.year.book', whole, True)['documents_booked'])

    def test_suggested_month_free_year_and_explicit_range_do_not_use_session_month(self):
        fixed = {'X-Assistant-Period': '2026-11', 'X-Assistant-Selection': '2026-09'}
        free = fixed | {'X-Assistant-Selection': 'free'}
        fixed_catalog = self.client.get(self.endpoint('/catalog'), headers=fixed).json()
        free_catalog = self.client.get(self.endpoint('/catalog'), headers=free).json()
        self.assertEqual('2026-09', fixed_catalog['context']['period'])
        self.assertEqual('2026-free', free_catalog['context']['period'])
        conversations = [self.client.get(self.endpoint('/conversation'), headers=h).json()['conversation']['id'] for h in (fixed, free)]
        self.assertNotEqual(*conversations)
        response = self.client.post(self.endpoint('/operations'), headers=free,
            json={'operation': 'fiscal.documents.list', 'arguments': {}, 'client_key': uuid4().hex})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual([f'2026-{n:02}' for n in range(1, 13)], response.json()['preview']['summary']['target']['periods'])
        explicit = self.prepare('fiscal.documents.list', {'scope': {'start': '2025-12', 'end': '2026-02'}})
        self.assertEqual(['2025-12', '2026-01', '2026-02'], explicit['preview']['summary']['target']['periods'])
        self.assertEqual('2026-11', self.client.get('/api/session').json()['period'])
        self.assertEqual(422, self.client.get(self.endpoint('/catalog'), headers=fixed | {'X-Assistant-Selection': '2026-99'}).status_code)

    def test_book_uses_requested_company_and_month_without_changing_workspace(self):
        self.production(self.a); self.production(self.b)
        result = self.run_operation('fiscal.books.generate', {'kind': 'fiscal-entries', 'model': 'reference-entries-p1a-v1',
            'scope': {'company': self.b['code'], 'period': '2026-09'}})
        self.assertEqual(self.b['id'], result['native_report']['company_id'])
        self.assertEqual('2026-09-01', result['native_report']['start'])
        self.assertEqual(self.a['id'], self.client.get('/api/session').json()['active_company_id'])
        self.assertEqual(200, self.client.get(result['download'], headers={'X-Assistant-Period': '2026-11'}).status_code)
        self.activate(self.b['id'])
        self.assertEqual(409, self.client.get(result['download'], headers={'X-Assistant-Period': '2026-11'}).status_code)

    def test_synchronized_xmls_prepare_book_correct_and_deliver_native_monthly_books(self):
        self.production(self.a)
        for month in (1, 2): self.receive(self.a, month, 40+month)
        mapping = self.client.post(self.scope('/fiscal-import-mappings'), json={
            'direction': 'incoming', 'model': '55', 'source_cfop': '5102', 'target_cfop': '1102',
            'valid_from': '2026-01-01', 'valid_to': '', 'reason': 'Associação sintética', 'responsible': 'Teste'})
        self.assertEqual(200, mapping.status_code, mapping.text)
        args = {'origin': 'NF-Stock', 'scope': {'start': '2026-01', 'end': '2026-02'}}
        listed = self.run_operation('fiscal.inbox.list', args)
        self.assertEqual({'2026-01','2026-02'}, {item['competence'] for item in listed['items']})
        row = self.prepare('fiscal.inbox.book', args)
        self.assertEqual(2, row['preview']['summary']['eligible'], row)
        with self.core.db.read() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM imports').fetchone()[0])
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM documents').fetchone()[0])
        self.approve(row)
        Engine.run_one(*self.app.state.assistant_operator.worker_state(), ident=row['id'])
        done = self.request('/operations/'+row['id'])
        self.assertEqual('completed', done['status'], done)
        self.assertEqual(2, len(done['result']['items']))
        docs = self.core.documents(self.a['id'])
        self.assertEqual(2, len(docs)); self.assertTrue(all(d['status']=='booked' for d in docs))
        duplicate = self.prepare('fiscal.inbox.book', args)
        self.assertEqual(2, duplicate['preview']['summary']['duplicates'])
        self.assertFalse(duplicate['preview']['summary']['can_execute'])
        doc = docs[0]
        corrected = self.run_operation('fiscal.documents.correct', {'id': doc['id'], 'version': doc['version'],
            'scope': {'period': doc['period']}, 'changes': {'receipt_date': doc['period']+'-06'}}, True)['document']
        self.run_operation('fiscal.documents.review', {'id': corrected['id'], 'version': corrected['version'], 'scope': {'period': doc['period']}}, True)
        books = self.run_operation('fiscal.books.generate', {'scope': args['scope'],
            'kind': 'fiscal-entries', 'model': 'reference-entries-p1a-v1'})
        for month in books['periods']:
            self.assertEqual(1, month['result']['row_count'])
            pdf = self.client.get(month['result']['download'], headers={'X-Assistant-Period': '2026-11'})
            self.assertEqual(200, pdf.status_code); self.assertTrue(pdf.content.startswith(b'%PDF-'))
        self.assertEqual('2026-11', self.client.get('/api/session').json()['period'])

    def test_session_switch_and_manual_change_invalidate_pending_work(self):
        self.production(self.a)
        from tests.test_core import CoreApiTests
        doc = self.core.create_document(self.a['id'], CoreApiTests.document(self), 'ficticio')
        args = {'id': doc['id'], 'version': doc['version'], 'changes': {'receipt_date': '2026-11-07'}}
        row = self.prepare('fiscal.documents.correct', args)
        self.core.update_document(self.a['id'], doc['id'], {'version': doc['version'], 'reason': 'Edição manual', 'receipt_date': '2026-11-08'}, 'manual')
        response = self.client.post(self.endpoint('/operations/'+row['id']+'/approve'), headers={'X-Assistant-Period': '2026-11'},
            json={'revision': row['revision'], 'preview_hash': row['preview_hash'], 'confirmed': True, 'reason': 'Não sobrescrever'})
        self.assertEqual(409, response.status_code, response.text)
        self.activate(self.b['id'])
        self.assertEqual(409, self.client.get(f"/api/companies/{self.a['id']}/assistant/v2/operations/{row['id']}", headers={'X-Assistant-Period':'2026-11'}).status_code)

    def test_native_accounting_finance_and_period_operations_preserve_manual_services(self):
        center = self.run_operation('accounting.cost_centers.create', {'code': 'AGENTE', 'name': 'Centro fictício'}, True)['record']
        corrected = self.run_operation('accounting.cost_centers.correct', {'id': center['id'], 'version': center['version'],
            'changes': {'name': 'Centro corrigido'}}, True)['record']
        self.assertEqual('Centro corrigido', self.core.cost_centers(self.a['id'])[0]['name'])
        self.assertEqual(center['version']+1, corrected['version'])
        from tests.test_core import CoreApiTests
        journal_args = CoreApiTests.journal(self); journal_args.pop('idempotency_key')
        journal = self.run_operation('accounting.journals.create', journal_args, True)['journal']
        reversal = self.run_operation('accounting.journals.reverse', {'id': journal['id'], 'date': '2026-12-01'}, True)
        self.assertEqual(journal['id'], reversal['journal']['reversal_of'])
        self.assertEqual(['2026-12'], reversal['target']['periods'])
        title = self.run_operation('financial.titles.create', {'kind': 'payable', 'description': 'Título sintético',
            'issue_date': '2026-11-01', 'due_date': '2026-12-10', 'amount': '100.00'}, True)['title']
        paid = self.run_operation('financial.titles.settle', {'id': title['id'], 'version': title['version'],
            'date': '2026-12-05', 'amount': '100.00'}, True)
        self.assertEqual(0, paid['title']['balance_cents'])
        self.assertIsNone(paid['journal'])
        for module in ('fiscal','accounting','financial','social'):
            self.run_operation(module+'.periods.close', {'scope': {'period': '2026-10'}}, True)
            self.assertTrue(self.core.periods(self.a['id'], '2026-10')[module]['closed'])
            self.run_operation(module+'.periods.reopen', {'scope': {'period': '2026-10'}}, True)
        self.assertEqual('fiscal', self.client.get('/api/session').json()['module'])

    def test_every_registered_native_projection_executes_in_real_database(self):
        from app.assistant_native import READS
        for operation, resource in READS.items():
            with self.subTest(resource=resource):
                result = self.run_operation(operation, {'limit': 10})
                self.assertEqual(resource, result['resource'])
                self.assertIsInstance(result['items'], list)

    def test_other_company_is_authorized_independently_and_private_links_stay_private(self):
        from fastapi.testclient import TestClient
        result = self.run_operation('fiscal.books.generate', {'kind': 'fiscal-entries', 'model': 'reference-entries-p1a-v1',
            'scope': {'company': self.b['code'], 'period': '2026-09'}})
        created = self.client.post('/api/users', json={'username': 'limited-agent', 'password': 'Synthetic-password-123!',
            'role': 'custom', 'company_ids': [self.a['id']], 'permissions': [
                {'company_id': self.a['id'], 'routine': 'fiscal.reports', 'action': action, 'effect': 'allow'} for action in ('read','export')]})
        self.assertEqual(201, created.status_code, created.text)
        with TestClient(self.app) as peer:
            login = peer.post('/api/login', json={'username': 'limited-agent', 'password': 'Synthetic-password-123!'}).json()
            peer.headers['X-CSRF-Token'] = login['csrf_token']
            self.activate(self.a['id'], client=peer)
            headers = {'X-Assistant-Period': '2026-11'}
            self.assertEqual(404, peer.get(result['download'], headers=headers).status_code)
            denied = peer.post(self.endpoint('/operations'), headers=headers, json={'operation': 'fiscal.books.generate',
                'arguments': {'kind': 'fiscal-entries', 'model': 'reference-entries-p1a-v1', 'scope': {'company': self.b['code'], 'period': '2026-09'}},
                'client_key': uuid4().hex})
            self.assertEqual(422, denied.status_code, denied.text)
            self.assertEqual('company_unavailable', denied.json()['code'])
            denied_write = peer.post(self.endpoint('/operations'), headers=headers, json={'operation': 'financial.titles.create',
                'arguments': {'kind': 'payable', 'description': 'Não permitido', 'issue_date': '2026-11-01',
                    'due_date': '2026-11-02', 'amount': '1.00'}, 'client_key': uuid4().hex})
            self.assertEqual(403, denied_write.status_code, denied_write.text)


from tests.test_postgres_operational import PostgresFixture, DSN


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL')
class PostgresWorkflowTests(PostgresFixture, WorkflowTests):
    pass
