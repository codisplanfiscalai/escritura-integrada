import time
from unittest import TestCase, skipUnless
import test_assistant_core as fixture
import test_core as core_fixture
from tests.test_postgres_operational import PostgresFixture, DSN


class AssistantOperationTests(TestCase):
    setUp = fixture.AssistantTests.setUp
    scope = fixture.AssistantTests.scope
    activate = fixture.AssistantTests.activate
    create_company = fixture.AssistantTests.create_company
    endpoint = fixture.AssistantTests.endpoint
    exchange = fixture.AssistantTests.exchange
    def document_ready(self):
        response = self.client.post(self.scope('/documents'), json=core_fixture.CoreApiTests.document(self))
        self.assertEqual(201, response.status_code, response.text)
        doc = response.json()
        # Existing review service remains the owner of document status.
        response = self.client.post(self.scope(f'/documents/{doc["id"]}/review'),
                                    json={'version':doc['version'], 'reason':'Conferência sintética para teste'})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def operation(self, suffix, payload, status=200):
        response = self.client.post(self.endpoint('operations/book-document/'+suffix), json=payload, headers=fixture.HEADER)
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def prepare(self, doc):
        return self.operation('preview', {'ids':[doc['id']]})

    def confirmation(self, preview):
        return {'preview_id':preview['id'], 'preview_hash':preview['preview_hash'],
                'reason':'Escrituração confirmada no teste', 'confirm':True}

    def test_confirmed_native_bookkeeping_is_durable_and_idempotent(self):
        doc = self.document_ready()
        preview = self.prepare(doc)
        self.assertTrue(preview['can_confirm'])
        with self.core.db.read() as conn:
            self.assertEqual('reviewed', conn.execute('SELECT status FROM documents WHERE id=?',(doc['id'],)).fetchone()[0])
        confirmation = self.confirmation(preview)
        self.operation('confirm', confirmation | {'confirm':False}, 422)
        first = self.operation('confirm', confirmation)
        self.assertTrue(first['completed'])
        again = self.operation('confirm', confirmation)
        self.assertTrue(again['duplicate'])
        with self.core.db.read() as conn:
            self.assertEqual('booked', conn.execute('SELECT status FROM documents WHERE id=?',(doc['id'],)).fetchone()[0])
            self.assertEqual(1, conn.execute("SELECT count(*) FROM audit WHERE company_id=? AND action='book' AND entity_id=?",(self.a['id'], str(doc['id']))).fetchone()[0])
        self.assertNotIn(doc['number'], str(self.calls))
        self.operation('cancel', {'preview_id':preview['id']}, 409)
        self.operation('cancel', {'preview_id':'x'*43}, 404)

    def test_revocation_changed_data_and_period_prevent_confirmation(self):
        doc = self.document_ready()
        preview = self.prepare(doc)
        self.granted = False
        self.operation('confirm', self.confirmation(preview), 403)
        self.granted = True
        with self.core.db.transaction() as conn:
            conn.execute('UPDATE documents SET version=version+1 WHERE id=?',(doc['id'],))
        self.operation('confirm', self.confirmation(preview), 409)
        self.activate(self.a['id'], '2026-12')
        self.operation('confirm', self.confirmation(preview), 409)

    def test_cancel_and_expiry_prevent_side_effects(self):
        doc = self.document_ready()
        preview = self.prepare(doc)
        self.operation('cancel', {'preview_id':preview['id']})
        self.operation('confirm', self.confirmation(preview), 409)
        preview = self.prepare(doc)
        with self.core.db.transaction() as conn:
            conn.execute('UPDATE bulk_previews SET expires_at=? WHERE id=?',(time.time()-1, preview['id']))
        self.operation('confirm', self.confirmation(preview), 409)

    def test_another_bulk_action_cannot_be_substituted(self):
        doc = self.document_ready()
        response = self.client.post(self.scope('/bulk-operations/preview'), json={
            'kind':'documents','action':'delete','period':'2026-11','ids':[doc['id']]})
        self.assertEqual(200, response.status_code, response.text)
        self.operation('confirm', self.confirmation(response.json()), 409)

    def test_acl_revoked_during_core_call_is_rechecked(self):
        doc = self.document_ready()
        preview = self.prepare(doc)
        def revoke():
            with self.core.db.transaction() as conn:
                conn.execute('UPDATE users SET active=0')
        self.on_request = revoke
        self.operation('confirm', self.confirmation(preview), 403)


@skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class PostgresAssistantOperationTests(PostgresFixture, AssistantOperationTests):
    pass
