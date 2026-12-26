"""Embedded acceptance: fictitious chat attachment -> native ledger -> correction -> native book."""
from pathlib import Path
import unittest
import json
from uuid import uuid4

import test_core as base
from app._assistant_vendor.argws_assistant.engine import Engine


class OperatorTests(unittest.TestCase):
    setUp = base.CoreApiTests.setUp
    tearDown = base.CoreApiTests.tearDown
    create_company = base.CoreApiTests.create_company
    activate = base.CoreApiTests.activate
    scope = base.CoreApiTests.scope
    def endpoint(self, suffix): return self.scope('/assistant/v2'+suffix)

    def request(self, suffix, payload=None, expected=200):
        headers = {'X-Assistant-Period': '2026-11'}
        response = (self.client.get(self.endpoint(suffix), headers=headers) if payload is None else
                    self.client.post(self.endpoint(suffix), headers=headers, json=payload))
        self.assertEqual(expected, response.status_code, response.text)
        return response.json()

    def enable_protocol_fixture(self):
        import httpx
        runtime = self.app.state.assistant_operator
        runtime.state()
        def response(request):
            self.assertEqual('api.openai.com', request.url.host)
            return httpx.Response(200, json={'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
                'content': [{'type': 'output_text', 'text': 'Resposta fictícia de homologação do protocolo.'}]}]})
        runtime.ai.transport = httpx.MockTransport(response)
        runtime.ai.configure({'revision': runtime.ai.settings()['revision'], 'api_key': 'test-not-real-key', 'model': 'gpt-protocol-fixture', 'enabled': True})

    def run_operation(self, name, arguments, approve=False):
        row = self.request('/operations', {'operation': name, 'arguments': arguments, 'client_key': uuid4().hex})
        if approve:
            row = self.request('/operations/'+row['id']+'/approve', {'revision': row['revision'],
                'preview_hash': row['preview_hash'], 'confirmed': True, 'reason': 'Conferência fictícia em homologação'})
        runtime = self.app.state.assistant_operator
        Engine.run_one(*runtime.worker_state())
        result = self.request('/operations/'+row['id'])
        self.assertEqual('completed', result['status'], result)
        return result['result']

    def test_ai_configuration_uses_native_administration_and_masks_key(self):
        from fastapi.testclient import TestClient
        path = '/api/system/assistant/settings'
        initial = self.client.get(path)
        self.assertEqual(200, initial.status_code, initial.text)
        response = self.client.put(path, json={'revision': initial.json()['revision'],
            'api_key': 'test-not-real-key', 'model': 'gpt-protocol-fixture', 'enabled': True})
        self.assertEqual(200, response.status_code, response.text)
        self.assertTrue(response.json()['configured'])
        self.assertNotIn('test-not-real-key', response.text)
        import httpx
        ai = self.app.state.assistant_operator.ai
        observed = []
        def models(request):
            observed.append(request)
            self.assertEqual('GET', request.method)
            self.assertEqual('/v1/models', request.url.path)
            return httpx.Response(200, json={'data': [{'id': 'selected-agent-model'}]})
        ai.transport = httpx.MockTransport(models)
        before = ai.settings()
        models_path = '/api/system/assistant/models'
        catalog = self.client.post(models_path, json={'revision': before['revision']})
        self.assertEqual(200, catalog.status_code, catalog.text)
        self.assertEqual([{'id': 'selected-agent-model'}], catalog.json()['items'])
        self.assertEqual('no-store', catalog.headers['cache-control'])
        self.assertEqual(before, ai.settings())
        self.assertNotIn('test-not-real-key', catalog.text)
        created = self.client.post('/api/users', json={'username': 'reader-ai', 'password': 'Senha-ficticia-reader-123!',
            'role': 'custom', 'company_ids': [self.a['id']], 'permissions': []})
        self.assertEqual(201, created.status_code, created.text)
        with TestClient(self.app) as peer:
            login = peer.post('/api/login', json={'username': 'reader-ai', 'password': 'Senha-ficticia-reader-123!'}).json()
            peer.headers.update({'X-CSRF-Token': login['csrf_token']})
            self.assertEqual(403, peer.get(path).status_code)
            self.assertEqual(403, peer.post(models_path, json={'revision': before['revision']}).status_code)
            self.assertEqual(1, len(observed))
            self.assertEqual(403, peer.put(path, json={'revision': 1, 'enabled': False}).status_code)
        self.assertTrue(self.client.get(path).json()['enabled'])

    def test_new_chat_xml_native_post_correction_and_official_book(self):
        with self.core.db.transaction() as conn:
            conn.execute("INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)",
                (self.a['id'], 'reception-company-preferences-v1', 'defaults', 'test',
                 json.dumps({'version': 1, 'nfe_environment': 'production', 'nfse_environment': 'production'}), '2026-11-01'))
        catalog = self.request('/catalog')
        from app._assistant_vendor.argws_assistant import __version__ as sdk_version
        self.assertEqual(sdk_version, catalog['core_version'])
        self.assertFalse(catalog['remote_provider_enabled'])
        self.assertEqual('production', catalog['context']['environment'])
        raw = (Path(__file__).parent/'fixtures/nfe_ficticia.xml').read_bytes()
        raw = raw.replace(b'12345678000195', self.a['tax_id'].encode()).replace(b'<tpAmb>2</tpAmb>', b'<tpAmb>1</tpAmb>')
        response = self.client.post(self.endpoint('/attachments'), headers={'X-Assistant-Period': '2026-11'},
            files=[('files', ('lote-ficticio.xml', raw, 'application/xml')), ('files', ('invalido.xml', b'not an XML', 'application/xml'))])
        self.assertEqual(200, response.status_code, response.text)
        uploaded = response.json()
        self.assertEqual(1, len(uploaded['errors']))
        ident = uploaded['items'][0]['id']
        analysis = self.request('/attachments/analyze', {'ids': [ident]})
        docs = analysis['items'][0]['analysis']['documents']
        self.assertFalse(analysis['executed'])
        with self.core.db.read() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM documents').fetchone()[0])
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM imports').fetchone()[0])
        arguments = {'items': [{'attachment_id': ident, 'selected': [doc['_selection'] for doc in docs],
            'document_overrides': {doc['_selection']: {'posting_date_confirmed': True, 'cfop': '1102'} for doc in docs}}]}
        result = self.run_operation('fiscal.attachments.book', arguments, True)
        created = result['items'][0]['result']
        self.assertEqual(1, created['documents_booked'])
        native = self.client.get(self.scope('/documents')).json()
        self.assertEqual(1, len(native))
        self.assertEqual('booked', native[0]['status'])
        changed = self.run_operation('fiscal.documents.correct', {'id': native[0]['id'], 'version': native[0]['version'],
            'changes': {'receipt_date': '2026-11-02'}}, True)['document']
        reviewed = self.run_operation('fiscal.documents.review', {'id': changed['id'], 'version': changed['version']}, True)
        self.assertEqual('booked', reviewed['document']['status'])
        book = self.run_operation('fiscal.books.generate', {'kind': 'fiscal-entries', 'model': 'reference-entries-p1a-v1'})
        self.assertTrue(book['artifact']['native'])
        self.assertEqual('Livro de entradas · 11/2026', book['artifact']['title'])
        self.assertEqual('livro-entradas-2026-11.pdf', book['artifact']['name'])
        self.assertEqual('booked', book['artifact']['filters']['status'])
        pdf = self.client.get(book['download'], headers={'X-Assistant-Period': '2026-11'})
        self.assertEqual(200, pdf.status_code, pdf.text[:100] if pdf.status_code != 200 else '')
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        # Re-uploading and confirming native import never duplicates the ledger.
        duplicated = self.run_operation('fiscal.attachments.book', arguments, True)
        self.assertTrue(duplicated['items'][0]['result']['duplicate'])
        self.assertEqual(1, len(self.client.get(self.scope('/documents')).json()))
        # Context switch cannot fetch the old private artifact through a direct URL.
        self.activate(self.b['id'])
        response = self.client.get(book['download'], headers={'X-Assistant-Period': '2026-11'})
        self.assertEqual(409, response.status_code)

    def test_native_backup_preserves_private_conversation_without_resuming_work(self):
        if getattr(self.core.db, 'backend', 'sqlite') != 'sqlite':
            self.skipTest('Este cenário valida o arquivo SQLite; recuperação PostgreSQL usa o fluxo pg_restore nativo.')
        from app import backup_archive
        from app._assistant_vendor.argws_assistant.store import Store
        self.enable_protocol_fixture()
        self.request('/messages', {'text': 'Conversa privada sintética para recuperação'})
        root = Path(self.tmp.name)
        archive = root/'native-backup.zip'
        checksum = backup_archive.build(self.core.db.path, archive)
        target = root/'isolated-restore'
        manifest = backup_archive.restore(archive, target, checksum)
        self.assertIn('assistant-state.zip', manifest['files'])
        original = self.app.state.assistant_operator.state()
        restored = Store(target/'assistant', 'escriture')
        self.assertEqual(original.installation, restored.installation)
        with restored.transaction() as conn:
            self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM objects WHERE kind='message'").fetchone()[0])

    def test_authorized_modules_are_available_without_switching_navigation(self):
        for module, operation, routine in [('accounting', 'accounting.journals.list', 'journals'),
                                            ('financial', 'financial.titles.list', 'titles')]:
            changed = self.client.post('/api/context', json={'company_id': self.a['id'], 'module': module, 'period': '2026-11'})
            self.assertEqual(200, changed.status_code, changed.text)
            payload = base.CoreApiTests.journal(self) if routine == 'journals' else {
                'kind': 'payable', 'description': 'Titulo ficticio do periodo', 'issue_date': '2026-11-01',
                'due_date': '2026-12-01', 'amount': '100.00'}
            result = self.client.post(self.scope('/'+routine), json=payload)
            self.assertEqual(201, result.status_code, result.text)
            listed = self.run_operation(operation, {})
            self.assertEqual(1, listed['total'])
            self.assertEqual(result.json()['id'], listed['items'][0]['id'])
            fiscal = self.run_operation('fiscal.documents.list', {})
            self.assertEqual('2026-11', fiscal['period'])
            self.assertEqual(module, self.client.get('/api/session').json()['module'])

    def test_peer_cannot_read_private_history_and_reader_cannot_book(self):
        from fastapi.testclient import TestClient
        self.enable_protocol_fixture()
        self.request('/messages', {'text': 'Conversa privada sintetica do primeiro usuario'})
        row = self.request('/operations', {'operation': 'fiscal.documents.list', 'arguments': {}, 'client_key': uuid4().hex})
        created = self.client.post('/api/users', json={'username': 'peer-assistant', 'password': 'Senha-ficticia-peer-123!',
            'role': 'custom', 'company_ids': [self.a['id']], 'permissions': [
                {'company_id': self.a['id'], 'routine': 'fiscal.documents', 'action': 'read', 'effect': 'allow'}]})
        self.assertEqual(201, created.status_code, created.text)
        with TestClient(self.app) as peer:
            login = peer.post('/api/login', json={'username': 'peer-assistant', 'password': 'Senha-ficticia-peer-123!'}).json()
            peer.headers.update({'X-CSRF-Token': login['csrf_token'], 'X-Assistant-Period': '2026-11'})
            self.activate(self.a['id'], client=peer)
            private = peer.get(self.endpoint('/conversation'))
            self.assertEqual(200, private.status_code, private.text)
            self.assertEqual([], private.json()['messages'])
            self.assertEqual(404, peer.get(self.endpoint('/operations/'+row['id'])).status_code)
            denied = peer.post(self.endpoint('/operations'), json={'operation': 'fiscal.documents.book',
                'arguments': {'id': 1, 'version': 1}, 'client_key': uuid4().hex})
            self.assertEqual(403, denied.status_code, denied.text)


from tests.test_postgres_operational import PostgresFixture, DSN


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class PostgresOperatorTests(PostgresFixture, OperatorTests):
    pass
