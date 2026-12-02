"""Session, ACL, data boundaries and transport for the optional Assistant."""
import base64
import hmac
import json
import os
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from app.assistant_core import CoreClient
from app.core import digest, now, pack
from app.reception_service import RUN_SCOPE
import test_core as fixture_source

SECRET = 'fixture-not-production-use-only-2026'
ENV = {'ESCRITURA_ASSISTANT_ENABLED': '1', 'ESCRITURA_ASSISTANT_URL': 'https://core.example.invalid',
       'ESCRITURA_ASSISTANT_SECRET': SECRET, 'ESCRITURA_ASSISTANT_INSTALLATION': 'lab'}
APP = {'contract_version': '1.0', 'app': 'escriture', 'actions': [
    {'id': 'xml_pending', 'mode': 'read', 'execution': 'host'},
    {'id': 'bookkeeping_preview', 'mode': 'draft', 'execution': 'host'},
    {'id': 'unexpected', 'mode': 'read', 'execution': 'host'}], 'knowledge': True}
HEADER = {'X-Assistant-Period': '2026-11'}


def token_parts(value):
    data, sig = value.rsplit('.', 1)
    assert hmac.compare_digest(hmac.digest(SECRET.encode(), data.encode(), 'sha256'),
                               base64.urlsafe_b64decode(sig + '='))
    payload = data.split('.', 1)[1]
    return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))


def entry(seq, logical, variant, kind='full_xml', month='2026-11'):
    return {'kind': kind, 'nsu': f'{seq:015d}', 'sha256': digest(f'synthetic:{variant}'.encode()),
            'catalog': {'xml_access_key': f'{logical:044d}', 'issue_date': f'{month}-13',
                        'direction': 'received', 'issuer_name': 'PRIVATE-SYNTHETIC-DO-NOT-TRANSFER'}}


class AssistantTests(TestCase):
    scope = fixture_source.CoreApiTests.scope
    activate = fixture_source.CoreApiTests.activate
    create_company = fixture_source.CoreApiTests.create_company

    def setUp(self):
        env = patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        fixture_source.CoreApiTests.setUp(self)
        self.addCleanup(fixture_source.CoreApiTests.tearDown, self)
        self.calls = []
        self.granted = True
        self.core_failure = None
        self.on_request = None
        self.knowledge_source = "Orientação"
        real_client = httpx.Client

        def make_client(**opts):
            self.assertIs(opts['trust_env'], False)
            self.assertIs(opts['follow_redirects'], False)
            return real_client(**opts, transport=httpx.MockTransport(self.exchange))
        mock = patch('app.assistant_core.httpx.Client', side_effect=make_client)
        # TestClient derives from the genuine Client and is not patched.
        mock.start()
        self.addCleanup(mock.stop)

    def exchange(self, request):
        self.assertEqual('core.example.invalid', request.url.host)
        self.assertNotIn('cookie', request.headers)
        self.assertNotIn('x-csrf-token', request.headers)
        token = request.headers['Authorization'].split()[1]
        claims = token_parts(token)
        self.assertEqual(('escriture', 'assistant-core'), (claims['iss'], claims['aud']))
        self.assertLessEqual(claims['exp'] - claims['iat'], 60)
        self.calls.append((request.url.path, claims, request.content, token))
        if self.on_request:
            self.on_request()
        if self.core_failure:
            return self.core_failure
        if request.url.path.startswith('/v1/authorizations/escriture/'):
            action = request.url.path.rsplit('/', 1)[1]
            self.assertEqual('action:' + action, claims['scope'])
            self.assertEqual({}, json.loads(request.content))
            mode = {'xml_pending':'read', 'bookkeeping_preview':'draft', 'book_document':'write'}[action]
            return httpx.Response(200 if self.granted else 403, json={
                'contract_version':'1.0', 'app':'escriture', 'action':action, 'mode':mode,
                'execution':'host', 'authorized':True, 'confirmation':'required' if mode == 'write' else 'none'})
        if request.url.path == '/v1/contracts':
            self.assertEqual(('GET', 'catalog', b''), (request.method, claims['scope'], request.content))
            return httpx.Response(200, json={'contract_version': '1.0', 'apps': [APP] if self.granted else []})
        self.assertEqual(('POST', 'knowledge'), (request.method, claims['scope']))
        self.assertEqual('/v1/knowledge/escriture/answer', request.url.path)
        self.assertIn('revisão da prévia', json.loads(request.content)['question'])
        return httpx.Response(200, json={'answer': 'Revise no Escriture.',
                              'sources': [{'title': self.knowledge_source, 'revision': 'v1', 'other': 'omitted'}]})

    def endpoint(self, suffix, cid=None):
        return self.scope('/assistant/v1/' + suffix, cid)

    def seed(self, key, entries, company=None, tax_id=None, environment='homologation'):
        company = company or self.a
        result = {'provider': 'nfe_distribution', 'environment': environment,
                  'entries': entries, 'target_tax_id': tax_id or company['tax_id'],
                  'period': '2026-12', 'file_id': 'not-opened-by-assistant'}
        with self.core.db.transaction() as conn:
            conn.execute('INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)',
                         (company['id'], RUN_SCOPE, key, digest(result), pack(result), now()))

    def test_local_typed_data_and_no_side_effects(self):
        self.seed('synthetic-receipt-1', [
            entry(1, 1, 'summary', 'summary'),  # removed from awaiting when full XML is available
            entry(2, 1, 'canonical'),
            entry(3, 2, 'summary-2', 'summary'),
            entry(4, 3, 'a'), entry(5, 3, 'b'),
            entry(6, 4, 'past', 'summary', '2026-10'),
            entry(7, 5, 'event', 'event'),
            {'kind': 'summary', 'nsu': '123'},  # no classified original, mark coverage partial
        ])
        self.seed('synthetic-branch-2', [entry(1, 2, 'full-other-unit')], tax_id='OTHER-BRANCH')
        self.seed('synthetic-other-company', [entry(1, 2, 'full-other-tenant')], company=self.b)
        self.seed('synthetic-other-env', [entry(1, 2, 'full-other-env')], environment='production')
        with self.core.db.read() as conn:
            before = {t: conn.execute(f'SELECT count(*) AS total FROM {t}').fetchone()['total']
                      for t in ('operations', 'documents', 'stored_files', 'imports')}
        with patch('app.file_store.read_file', side_effect=AssertionError('original loaded')), patch(
                'app.reception_service.ReceptionService.query', side_effect=AssertionError('external access')):
            self.assertTrue(self.client.get('/api/session').json()['assistant_enabled'])
            cat = self.client.get(self.endpoint('catalog'), headers=HEADER)
            self.assertEqual(200, cat.status_code, cat.text)
            self.assertEqual(['xml_pending', 'bookkeeping_preview'], [i['id'] for i in cat.json()['actions']])
            pending = self.client.get(self.endpoint('actions/xml_pending'), headers=HEADER)
            self.assertEqual(200, pending.status_code, pending.text)
            expected = {'period': '2026-11', 'awaiting_xml': 1, 'versions_pending_review': 1, 'incomplete_coverage': True}
            self.assertEqual(expected, pending.json())
            preview = self.client.get(self.endpoint('actions/bookkeeping_preview'), headers=HEADER)
            self.assertEqual(200, preview.status_code, preview.text)
            self.assertEqual(expected | {'eligible_for_review': 1, 'external_write': False}, preview.json())
            self.assertEqual('no-store', preview.headers['cache-control'])
            answer = self.client.get(self.endpoint('knowledge/bookkeeping'), headers=HEADER)
            self.assertEqual(200, answer.status_code, answer.text)
            self.assertEqual({'answer': 'Revise no Escriture.', 'sources': [{'title': 'Orientação', 'revision': 'v1'}]},
                             answer.json())
        with self.core.db.read() as conn:
            self.assertEqual(before, {t: conn.execute(f'SELECT count(*) AS total FROM {t}').fetchone()['total']
                                      for t in before})
        self.assertTrue(all(c[1]['tenant'] == f"lab:{self.a['id']}" and c[1]['role'] == 'admin' for c in self.calls))
        self.assertEqual(len(self.calls), len({c[1]['jti'] for c in self.calls}))
        wire = str(self.calls)
        self.assertNotIn(self.a['tax_id'], wire)
        self.assertNotIn('PRIVATE-SYNTHETIC-DO-NOT-TRANSFER', wire)
        self.assertNotIn(self.client.cookies['escritura_session'], wire)

    def test_session_acl_immutable_context_and_fail_closed(self):
        with TestClient(self.app) as anonymous:
            self.assertEqual(401, anonymous.get(self.endpoint('catalog'), headers=HEADER).status_code)
        self.assertEqual(409, self.client.get(self.endpoint('catalog', self.b['id']), headers=HEADER).status_code)
        self.assertEqual(409, self.client.get(self.endpoint('catalog'), headers={'X-Assistant-Period': '2026-12'}).status_code)
        self.assertEqual(422, self.client.get(self.endpoint('catalog') + '?tenant=other', headers=HEADER).status_code)
        self.assertEqual([], self.calls)
        self.granted = False
        self.assertEqual(403, self.client.get(self.endpoint('actions/xml_pending'), headers=HEADER).status_code)
        self.granted = True
        self.core_failure = httpx.Response(302, headers={'Location': 'https://other.invalid'})
        self.assertEqual(503, self.client.get(self.endpoint('catalog'), headers=HEADER).status_code)
        self.core_failure = None
        self.on_request = lambda: self.activate(self.b['id'])
        self.assertEqual(409, self.client.get(self.endpoint('actions/xml_pending'), headers=HEADER).status_code)

    def test_demo_knowledge_is_not_operational_guidance(self):
        self.knowledge_source = 'FAQ demo: revisar documentos'
        response = self.client.get(self.endpoint('knowledge/bookkeeping'), headers=HEADER)
        self.assertEqual(200, response.status_code, response.text)
        self.assertIn('não há orientação operacional', response.json()['answer'])
        self.assertNotIn('Revise no Escriture.', response.json()['answer'])

    def test_read_permission_does_not_grant_bookkeeping(self):
        with self.core.db.transaction() as conn:
            owner = conn.execute('SELECT id FROM users').fetchone()['id']
            conn.execute("UPDATE users SET role='operator' WHERE id=?", (owner,))
            conn.execute("INSERT INTO user_companies(user_id,company_id) VALUES (?,?)", (owner, self.a['id']))
            conn.execute("INSERT INTO user_permissions(user_id,company_id,routine,action,effect) VALUES (?,?,?,'read','allow')",
                         (owner, self.a['id'], 'fiscal.imports'))
        actual = self.client.get(self.endpoint('catalog'), headers=HEADER)
        self.assertEqual(200, actual.status_code, actual.text)
        self.assertEqual(['xml_pending'], [a['id'] for a in actual.json()['actions']])
        self.assertEqual(403, self.client.get(self.endpoint('actions/bookkeeping_preview'), headers=HEADER).status_code)
        self.assertEqual('operator', self.calls[0][1]['role'])

    def test_disabled_and_default_http_boundary(self):
        with patch.dict(os.environ, {'ESCRITURA_ASSISTANT_ENABLED': '0'}):
            self.assertIsNone(CoreClient.from_env())
        with patch.dict(os.environ, {'ESCRITURA_ASSISTANT_URL': 'http://core:8000'}):
            self.assertEqual('http://core:8000', CoreClient.from_env().origin)
        for target in ('http://external.invalid', 'http://core:80', 'https://example.test/path',
                       'https://user:pass@example.test', 'https://example.test?token=x'):
            with patch.dict(os.environ, {'ESCRITURA_ASSISTANT_URL': target}), self.assertRaises(ValueError):
                CoreClient.from_env()
