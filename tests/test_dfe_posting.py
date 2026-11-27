"""DF-e sources are booked once; test using the local fiscal domain and fake transport."""
import unittest

from app import assisted_receipts, assisted_store, intake, reception_posting
from app.core import digest
from app.reception_transport import RemoteReply
from test_reception import SUMMARY, response
import test_reception_remote as remote

MATRIX = remote.MATRIX


class DfePostingTests(unittest.TestCase):
    setUp = remote.CaptureApiTests.setUp
    setUpBase = remote.CaptureApiTests.setUpBase
    tearDown = remote.CaptureApiTests.tearDown
    create_company = remote.CaptureApiTests.create_company
    scope = remote.CaptureApiTests.scope
    activate = remote.CaptureApiTests.activate
    query = remote.CaptureApiTests.query

    def setup_posting(self, client=True, incoming=False):
        self.raw = (self.raw.replace(b'<tpAmb>2', b'<tpAmb>1')
                    .replace(b'</total>', b'<IBSCBSTot><gCBS><vCBS>1.00</vCBS></gCBS>'
                             b'<gIBS><vIBS>2.00</vIBS></gIBS></IBSCBSTot></total>'))
        # Authorized synthetic company-issued NF-e. Replace both party fields
        # and the CNPJ encoded in the original/protocol key.
        if incoming:
            self.raw = self.raw.replace(b'</dhEmi>', b'</dhEmi><dhSaiEnt>2026-11-06T10:30:00-03:00</dhSaiEnt>')
            mapping = self.client.post(self.scope('/fiscal-import-mappings'), json={
                'direction':'incoming', 'model':'55', 'source_cfop':'5102', 'target_cfop':'1102',
                'valid_from':'2026-01-01', 'valid_to':'', 'reason':'Associação fictícia', 'responsible':'Teste'})
            self.assertLess(mapping.status_code,300,mapping.text)
        else:
            self.raw = (self.raw.replace(b'<CNPJ>11222333000181', b'<CNPJ>12345678000195')
                        .replace(b'87654321000198', MATRIX.encode()))
        self.settings_path = self.scope('/reception/nfe_distribution/bookkeeping-settings')
        self.settings = {'enabled': True, 'version': 0, 'client_enabled': client, 'rules': [{
            'direction': 'incoming' if incoming else 'outgoing', 'cfop': '1102' if incoming else '5102', 'classification': '00',
            'treatment': {'code': 'SYNTHETIC', 'book_mode': 'other_excluding_ipi',
                'valid_from': '2026-01-01', 'source': 'Regra fictícia', 'responsible': 'Teste'},
        }]}
        result = self.client.put(self.settings_path, json=self.settings)
        self.assertEqual(200, result.status_code, result.text)

    def capture(self, items, key='test-dfe-00001', last='2', max_nsu='10'):
        self.transport.reply = RemoteReply(200, response(items, last=last, maximum=max_nsu, environment='1'))
        return self.query(key, environment='production')

    def results(self, cid=None):
        with self.core.db.read() as conn:
            return [r['result_json'] for r in conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=?',
                    (cid or self.a['id'], reception_posting.RESULT))]

    def get_panel(self, channel='all'):
        r = self.client.get(self.scope('/assisted'), params={
            'env': assisted_store.BETA, 'period': '2026-11', 'channel': channel})
        self.assertEqual(200,r.status_code,r.text)
        return r.json()

    def test_shared_key_booked_once_with_both_sources_visible(self):
        self.setup_posting()
        cid = self.a['id']
        self.capture([('1','procNFe_v4.00.xsd',self.raw),('2','resNFe_v1.01.xsd',SUMMARY)])
        self.assertTrue(assisted_receipts.backfill(self.core.db))
        self.assertEqual(100,self.get_panel('dfe')['totals']['xml_issued'])
        with self.core.db.transaction() as conn:
            protocol = intake.receive(conn,cid,'test-intake',MATRIX,assisted_store.BETA,'ERP','nota.xml',self.raw)['protocol']
        self.assertTrue(intake.process(self.core.db))
        self.assertTrue(reception_posting.run_one(self.core, self.service))
        self.assertTrue(reception_posting.run_one(self.core, self.service))
        self.assertFalse(reception_posting.run_one(self.core, self.service))
        docs = self.core.documents(cid)
        self.assertEqual(1,len(docs),self.results())
        self.assertEqual('booked',docs[0]['status'])
        self.assertEqual(digest(self.raw),docs[0]['source_hash'])
        for channel in ('dfe','client','all'):
            panel = self.get_panel(channel)
            self.assertEqual(1,panel['count'])
            row = panel['rows'][0]
            self.assertTrue(row['from_dfe'])
            self.assertTrue(row['from_client'])
            self.assertTrue(row['already_booked'])
            self.assertIsNone(panel['totals']['xml_issued'])
        self.assertEqual(2,len(self.results()))
        downloaded = self.client.get(self.scope(f'/assisted/inbox/{protocol}/original?position=1'))
        self.assertEqual(self.raw,downloaded.content)
        self.assertIn('.xml',downloaded.headers['content-disposition'])

    def test_conflicting_versions_are_preserved_and_pending_review(self):
        self.setup_posting()
        version = self.raw.replace(b'PRODUTO FICTICIO SEM VALOR FISCAL',b'VERSAO FICTICIA')
        self.capture([('1','procNFe_v4.00.xsd',self.raw),('2','procNFe_v4.00.xsd',version)])
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual([],self.core.documents(self.a['id']))
        self.assertTrue(all('versão' in value for value in self.results()))
        original = self.client.get(self.scope('/imports/reception/receipts/test-dfe-00001/documents/1/download'))
        self.assertEqual(self.raw,original.content)

    def test_disabling_automation_before_commit_preserves_acervo(self):
        self.setup_posting()
        self.capture([('1','procNFe_v4.00.xsd',self.raw)])
        r = self.client.put(self.settings_path,json=self.settings | {'enabled':False,'version':1})
        self.assertEqual(200,r.status_code,r.text)
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual([], self.core.documents(self.a['id']))
        self.assertIn('configuração',self.results()[0])

    def test_cancelled_document_stays_for_review_before_indexing(self):
        self.setup_posting()
        key = self.raw.split(b'<chNFe>',1)[1].split(b'</chNFe>',1)[0].decode()
        event = (f'<procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe">'
                 f'<retEvento><infEvento><tpAmb>1</tpAmb><cStat>135</cStat><chNFe>{key}</chNFe>'
                 f'<tpEvento>110111</tpEvento><nProt>000000000000001</nProt></infEvento></retEvento></procEventoNFe>').encode()
        self.capture([('1','procNFe_v4.00.xsd',self.raw),('2','procEventoNFe_v1.00.xsd',event)])
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual([],self.core.documents(self.a['id']))
        self.assertIn('Cancelamento',self.results()[0])

    def test_closed_competence_keeps_original_without_book_entry(self):
        self.setup_posting()
        self.core.set_period(self.a['id'],{'period':'2026-11','module':'fiscal','reason':'teste'},'test',True)
        self.capture([('1','procNFe_v4.00.xsd',self.raw)])
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        self.assertEqual([],self.core.documents(self.a['id']))
        self.assertIn('fechada',self.results()[0].lower())

    def test_dfe_books_incoming_using_validated_company_cfop(self):
        self.setup_posting(incoming=True)
        self.capture([('1','procNFe_v4.00.xsd',self.raw)])
        self.assertTrue(reception_posting.run_one(self.core,self.service))
        docs = self.core.documents(self.a['id'])
        self.assertEqual(1,len(docs),self.results())
        self.assertEqual(('incoming','booked','1102','2026-11-06'),
                         tuple(docs[0][field] for field in ('direction','status','cfop','posting_date')))
