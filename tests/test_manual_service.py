"""Manual service books work without receiving an XML or publishing a profile."""
import unittest

import test_core as fixtures
from test_reception_bookkeeping import xml
from test_reception_remote import MATRIX, BRANCH


class ManualServiceTests(unittest.TestCase):
    setUp = fixtures.CoreApiTests.setUp
    tearDown = fixtures.CoreApiTests.tearDown
    create_company = fixtures.CoreApiTests.create_company
    activate = fixtures.CoreApiTests.activate
    scope = fixtures.CoreApiTests.scope

    def company_for_service(self):
        self.a = self.create_company('MANUAL-SERVICO','112223330001')
        self.activate(self.a['id'])
        return self.a['id']

    def payload(self, number, direction='outgoing', **changes):
        return {'number':str(number),'series':'1','direction':direction,'issue_date':'2026-11-06',
                'declared_competence':'2026-11-01','posting_date':'2026-11-07','target':MATRIX,
                'partner_name':'Empresa sintética','partner_tax_id':BRANCH,'municipality':'3550308',
                'service_code':'010101','description':'Teste de serviços','total':'123.45','iss_mode':'2',
                'amounts':{'base':'100.00','iss':'5.00','iss_withheld':'5.00','net':'118.45'}} | changes

    def save(self, body, code=201):
        r=self.client.post(self.scope('/service-books/manual'),json=body)
        self.assertEqual(code,r.status_code,r.text)
        return r.json()

    def book(self, doc):
        path=self.scope('/documents/'+str(doc['id']))
        reviewed=self.client.post(path+'/review',json={'version':doc['version'],'reason':'Conferência sintética'})
        self.assertEqual(200,reviewed.status_code,reviewed.text)
        r=self.client.post(path+'/book',json={'version':reviewed.json()['version'],'reason':'Escrituração sintética'})
        self.assertEqual(200,r.status_code,r.text)
        return r.json()['document']

    def test_manual_create_edit_book_and_totals_by_role(self):
        self.company_for_service()
        first=self.save(self.payload(1))
        second=self.save(self.payload(2,'incoming'))
        third=self.save(self.payload(3))
        self.assertEqual('pending',first['status'])
        r=self.client.put(self.scope('/service-books/manual/'+str(first['id'])),json=self.payload(1,total='124.45',version=first['version']))
        self.assertEqual(200,r.status_code,r.text)
        self.assertEqual(12445,r.json()['total_cents'])
        self.assertEqual('booked',self.book(r.json())['status'])
        self.assertEqual('booked',self.book(second)['status'])
        self.assertEqual('booked',self.book(third)['status'])
        report=self.client.get(self.scope('/assisted/service-books?env=beta-producao&period=2026-11'))
        self.assertEqual(200,report.status_code,report.text)
        self.assertEqual(24790,report.json()['totals']['outgoing']['accounting'])
        self.assertEqual(12345,report.json()['totals']['incoming']['accounting'])
        r=self.client.get(self.scope('/service-books?period=2026-11&registration=registered'))
        self.assertEqual(3,len(r.json()['rows']))
        self.assertEqual(3,len({d['ref'] for d in r.json()['rows']}))
        with self.core.db.read() as conn:
            self.assertEqual(0,conn.execute('SELECT count(*) FROM journals WHERE company_id=?',(self.a['id'],)).fetchone()[0])

    def test_booking_from_service_tab_uses_the_existing_document(self):
        self.company_for_service()
        created=self.save(self.payload(10))
        review=self.client.post(self.scope(f"/documents/{created['id']}/review"),json={
            'version':created['version'],'reason':'Conferência sintética'})
        self.assertEqual(200,review.status_code,review.text)
        row=self.client.get(self.scope('/service-books?period=2026-11')).json()['rows'][0]
        checked=self.client.post(self.scope('/service-books/confirm'),json={
            'period':'2026-11','posting_date':'2026-11-07','reason':'Confirmação sintética',
            'selection':{row['ref']:row['revision']}})
        self.assertEqual(200,checked.status_code,checked.text)
        self.assertEqual({'ref':row['ref'],'number':'10','result':'booked','document_id':created['id']},checked.json()['results'][0])

    def test_manual_key_and_municipal_number_prevent_repeated_entries(self):
        self.company_for_service()
        doc=self.save(self.payload(1))
        same=self.save(self.payload(1))
        self.save(self.payload('001'),409)
        self.assertEqual(doc['id'],same['id'])
        self.save(self.payload(1,total='222.00'),409)
        self.save(self.payload(1,key=f'{1:050d}'),409)
        first=self.save(self.payload(2,key=f'{2:050d}'))
        self.save(self.payload(2),409)
        self.assertEqual(2,len(self.core.documents(self.a['id'],'2026-11')))
        other=self.save(self.payload(2,key=f'{2:050d}',direction='incoming'))
        self.assertNotEqual(other['id'],first['id'])

    def test_closed_competence_rejects_manual_and_existing_booking(self):
        cid=self.company_for_service()
        self.core.set_period(cid,{'period':'2026-11','module':'fiscal','reason':'Fechamento sintético'},'teste',True)
        self.save(self.payload(1),409)

    def test_later_xml_with_same_municipal_identity_requires_review(self):
        from base64 import b64encode
        self.company_for_service()
        manual=self.save(self.payload(1))
        preview=self.client.post(self.scope('/imports/preview'),json={'filename':'nota.xml','period':'2026-11',
          'options':{'posting_date':'2026-11-07'},'content_base64':b64encode(xml()).decode()})
        self.assertEqual(200,preview.status_code,preview.text)
        batch=preview.json()
        response=self.client.post(self.scope(f"/imports/{batch['id']}/confirm"),json={'preview_hash':batch['preview_hash']})
        self.assertEqual(409,response.status_code,response.text)
        self.assertEqual([manual['id']],[d['id'] for d in self.core.documents(self.a['id'],'2026-11')])

    def test_imported_service_cannot_be_edited_by_manual_route(self):
        from base64 import b64encode
        self.company_for_service()
        preview=self.client.post(self.scope('/imports/preview'), json={'filename':'nota.xml','period':'2026-11',
          'options':{'posting_date':'2026-11-07'},'content_base64':b64encode(xml()).decode()})
        self.assertEqual(200,preview.status_code,preview.text)
        batch=preview.json()
        result=self.client.post(self.scope(f"/imports/{batch['id']}/confirm"),json={'preview_hash':batch['preview_hash']})
        self.assertEqual(200,result.status_code,result.text)
        doc_id=result.json()['document_ids'][0]
        r=self.client.put(self.scope('/service-books/manual/'+str(doc_id)),json=self.payload(1,version=1))
        self.assertEqual(409,r.status_code,r.text)
        self.assertEqual('service_manual_only',r.json()['code'])
