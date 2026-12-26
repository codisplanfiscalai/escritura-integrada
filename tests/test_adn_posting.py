"""Durable service posting, role segregation and the assisted book totals."""
import json
import unittest

from app import assisted_store, intake, reception_posting
from app.reception_transport import RemoteReply
import test_reception_adn as adn
from test_reception_bookkeeping import xml


class AdnPostingTests(unittest.TestCase):
    setUp = adn.AdnCaptureTests.setUp
    setUpBase = adn.AdnCaptureTests.setUpBase
    tearDown = adn.AdnCaptureTests.tearDown
    create_company = adn.AdnCaptureTests.create_company
    activate = adn.AdnCaptureTests.activate
    scope = adn.AdnCaptureTests.scope

    def setup_posting(self, **settings):
        profile = self.client.put(self.scope('/service-bookkeeping-profile'),json={
            'version':0,'base':True,'iss':True,'iss_withheld':True,
            'source':'Perfil sintético','responsible':'Teste'})
        self.assertEqual(200,profile.status_code,profile.text)
        result = self.client.put(self.scope('/reception/nfse_adn/bookkeeping-settings'),json={
            'version':0,'outgoing':True,'incoming':True,'client_enabled':True, **settings})
        self.assertEqual(200,result.status_code,result.text)

    def note(self, number, incoming=False, base=True):
        return xml(number,incoming,base=base).replace(
            b'<NFSe xmlns=',b'<NFSe versao="1.00" xmlns=').replace(
            b'<valores><vBC>',b'<IBSCBS><totCIBS><gCBS><vCBS>1.00</vCBS></gCBS></totCIBS></IBSCBS><valores><vBC>')

    def capture(self, *packets, environment='production'):
        self.transport.reply = RemoteReply(200,json.dumps(adn.page(list(packets),
            environment='PRODUCAO' if environment=='production' else 'PRODUCAO_RESTRITA')).encode())
        result = self.client.post(self.scope('/imports/reception/query'),json={
            'provider':'nfse_adn','environment':environment,'period':'2026-11',
            'idempotency_key':'synthetic-auto-adn-'+environment})
        self.assertEqual(200,result.status_code,result.text)
        self.assertEqual('received',result.json()['state'],result.text)

    def packet(self, nsu, number, **options):
        return adn.packet(nsu,xml=self.note(number,**options)) | {'ChaveAcesso':f'{number:050d}'}

    def drain(self):
        for _ in range(10):
            if not reception_posting.run_one(self.core,self.app.state.reception):
                break
        else:
            self.fail('Queue did not drain')
        with self.core.db.read() as conn:
            return [json.loads(r['result_json']) for r in conn.execute(
                'SELECT result_json FROM operations WHERE company_id=? AND scope=? ORDER BY key',
                (self.a['id'],reception_posting.RESULT))]

    def test_nfstock_opt_in_then_adn_same_fiscal_content_posts_once(self):
        self.setup_posting(nfstock_enabled=True,client_enabled=False)
        raw=self.note(731)
        with self.core.db.transaction() as c:
            intake.queue_original(c,self.a['id'],'fixture',self.a['tax_id'],'documental','NF-Stock','nfse.xml',raw)
        self.assertTrue(intake.process(self.core.db))
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual(1,len(self.core.documents(self.a['id'])))
        self.capture(adn.packet(1,xml=raw+b'\n') | {'ChaveAcesso':f'{731:050d}'})
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual(1,len(self.core.documents(self.a['id'])))
        self.assertEqual({'booked','existing'}, {r['status'] for r in self.drain()})

    def assisted(self, path='', **params):
        result = self.client.get(self.scope('/assisted'+path),params={
            'env':'beta-producao','period':'2026-09',**params})
        self.assertEqual(200,result.status_code,result.text)
        return result.json()

    def receive_client(self, raw):
        with self.core.db.transaction() as conn:
            item = intake.receive(conn,self.a['id'],'synthetic-erp',adn.MATRIX,assisted_store.BETA,
                                  'ERP','nfse.xml',raw)
        self.assertTrue(intake.process(self.core.db))
        return item['protocol']

    def test_book_both_roles_and_count_overlapping_client_only_once(self):
        self.setup_posting()
        self.capture(self.packet(1,1),self.packet(2,2,incoming=True))
        protocol=self.receive_client(self.note(1))
        self.activate(self.a['id'], '2026-09')
        before=self.assisted(channel='adn')
        self.assertEqual(2,before['count'])
        self.assertEqual(100,before['totals']['xml_issued'])
        results = self.drain()
        docs = self.core.documents(self.a['id'],'2026-09')
        self.assertEqual(2,len(docs),results)
        self.assertEqual({'outgoing','incoming'},{r['direction'] for r in docs})
        self.assertTrue(all(r['status']=='booked' and r['posting_date']=='2026-09-01' for r in docs),docs)
        self.assertEqual(3,len(results),results)
        self.assertEqual(1,sum(r['status']=='existing' for r in results),results)
        report=self.assisted('/service-books')
        for direction in ('outgoing','incoming'):
            self.assertEqual({'documents':1,'accounting':10000,'base':10000,'iss':200,'iss_withheld':200},
                             report['totals'][direction])
        view=self.assisted(channel='adn')
        self.assertEqual(2,view['count'])
        self.assertTrue(any(r['from_adn'] and r['from_client'] for r in view['rows']))
        self.assertTrue(all(r['already_booked'] for r in view['rows']))
        self.assertIsNone(view['totals']['xml_issued'])
        pdf=self.client.get(self.scope('/imports/reception/receipts/synthetic-auto-adn-production/documents/1/auxiliary'))
        self.assertTrue(pdf.content.startswith(b'%PDF-'),pdf.text[:200] if not pdf.is_success else '')
        fetched=self.client.get(self.scope(f'/assisted/inbox/{protocol}/original?position=1'))
        self.assertEqual(self.note(1),fetched.content)

    def test_separates_roles_and_missing_iss_base(self):
        self.setup_posting(incoming=False)
        self.capture(self.packet(1,1,base=False),self.packet(2,2,incoming=True))
        results=self.drain()
        self.assertEqual([],self.core.documents(self.a['id'],'2026-09'))
        self.assertTrue(any('base de cálculo' in r['reason'] for r in results),results)
        self.assertTrue(any('desativada' in r['reason'] for r in results),results)

    def test_incoming_and_event_hold_note(self):
        self.setup_posting()
        event = (b'<evento xmlns="http://www.sped.fazenda.gov.br/nfse"><infEvento><nSeqEvento>1</nSeqEvento>'
                 b'<pedRegEvento><infPedReg><tpAmb>1</tpAmb><chNFSe>'+f'{1:050d}'.encode()+
                 b'</chNFSe><e101101/></infPedReg></pedRegEvento></infEvento></evento>')
        self.capture(self.packet(1,1),adn.packet(2,kind='EVENTO',xml=event)|{'ChaveAcesso':f'{1:050d}'})
        results=self.drain()
        self.assertEqual([],self.core.documents(self.a['id'],'2026-09'))
        self.assertIn('evento',results[0]['reason'].lower())
        self.activate(self.a['id'], '2026-09')
        self.assertEqual('Evento de NFS-e em revisão',self.assisted(channel='adn')['rows'][0]['status'])
