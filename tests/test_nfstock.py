"""Synthetic MS-Exportação contract and durable intake; network is injected."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.core import DomainError
from app.intake import process, receive
from app.nfstock import CONFIG
from app.reception_vault import CompanyA1Vault
from tests import test_core as base
from tests.test_postgres_operational import PostgresFixture
from tests.test_document_preview import synthetic_xml


class NFStockTests(unittest.TestCase):
    setUpBase = base.CoreApiTests.setUp
    tearDownBase = base.CoreApiTests.tearDown
    create_company = base.CoreApiTests.create_company
    activate = base.CoreApiTests.activate
    scope = base.CoreApiTests.scope

    def setUp(self):
        self.setUpBase()
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = 100.0
        self.calls, self.responses = [], []
        self.sync = self.app.state.nfstock
        self.sync.fetch = self.fetch
        self.sync.clock = lambda: self.clock
        self.sync.vault = CompanyA1Vault(self.core.db, directory=Path(self.dir.name) / 'keys')
        self.cid, self.target = self.a['id'], self.a['tax_id']
        self.uid = self.client.get('/api/session').json()['user']['id']
        self.raw = synthetic_xml('auditor_demo',self.target)
        r = self.client.post(self.scope('/integrations/nfstock/settings'),json={
            'crm':'52','targets':[self.target],'interval_minutes':60,'token':'fixture-bearer-123'})
        self.assertEqual(200,r.status_code,r.text)
        self.assertNotIn('fixture-bearer-123',r.text)

    def tearDown(self):
        self.tearDownBase()

    def fetch(self,crm,target,token,cursor,page,xml=True):
        self.assertEqual(('000052',self.target,'fixture-bearer-123'),(crm,target,token))
        self.calls.append((cursor,page,xml))
        response = self.responses.pop(0)
        if isinstance(response,Exception):
            raise response
        return response

    def page(self,pages,number,total,*nsus):
        return {'total':total,'paginas':pages,'pagina':number,
                'documentos':[{'nsu':n,'modelo':'55','xml':self.raw.decode()} for n in nsus]}

    def cursor(self):
        return self.sync.public(self.cid,self.uid)['states'][self.target]['cursor']

    def test_partial_rate_limit_resume_dedup_and_conference(self):
        limited=DomainError('Limite de consultas.',429,'nfstock_rate_limit')
        limited.wait=90
        self.responses.extend([self.page(2,1,2,7),limited])
        partial=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('partial',0,1),(partial['state'],self.cursor(),partial['queued']))
        with self.assertRaises(DomainError) as blocked:
            self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(429,blocked.exception.status)
        with self.core.db.read() as conn:
            self.assertEqual(1,conn.execute("SELECT count(*) FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])
        self.clock+=91
        self.responses.extend([self.page(2,1,2,7),self.page(2,2,2,8)])
        complete=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('completed',8),(complete['state'],self.cursor()))
        self.assertEqual([(0,1,True),(0,2,True),(0,1,True),(0,2,True)],self.calls)
        self.assertEqual([],self.sync.due())
        self.clock += 3601
        self.assertEqual([(self.cid,self.uid,self.target)],self.sync.due())
        self.responses.append(self.page(0,0,0))
        self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual((8,1,True),self.calls[-1])
        with self.core.db.transaction() as conn:
            receive(conn,self.cid,'erp-fixture',self.target,'documental','ERP','fixture.xml',self.raw)
        while process(self.core.db):
            pass
        with self.core.db.read() as conn:
            rows=conn.execute('SELECT DISTINCT origin,sha,state FROM intake_batches ORDER BY origin').fetchall()
            self.assertEqual(['ERP','NF-Stock'],[r['origin'] for r in rows])
            self.assertEqual(1,len({r['sha'] for r in rows}))
            self.assertEqual(['concluido','concluido'],[r['state'] for r in rows])
        self.assertEqual([],self.core.documents(self.cid))

    def test_cte_cancellation_waits_for_matching_original_and_rejects_divergence(self):
        from xml.etree import ElementTree as ET
        ns = "{http://www.portalfiscal.inf.br/cte}"
        note = synthetic_xml('auditor_cte',self.target)
        root = ET.fromstring(note)
        prefix = f'{ns}protCTe/{ns}infProt/'
        old_key = root.findtext(prefix+ns+'chCTe')
        key = old_key[:6]+self.target+old_key[20:]
        note = note.replace(old_key.encode(),key.encode())
        authorization = root.findtext(prefix+ns+'nProt')
        env = root.findtext(prefix+ns+'tpAmb')
        self.assertTrue(authorization)
        fields = (f'<tpAmb>{env}</tpAmb><chCTe>{key}</chCTe>'
                  '<tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento>')
        cancel=(f'<procEventoCTe xmlns="{ns[1:-1]}" versao="4.00"><eventoCTe><infEvento>'
                f'<CNPJ>{self.target}</CNPJ>{fields}<detEvento><evCancCTe><nProt>{authorization}</nProt>'
                '</evCancCTe></detEvento></infEvento></eventoCTe>'
                f'<retEventoCTe><infEvento>{fields}<cStat>135</cStat><nProt>129260000000042</nProt>'
                '<dhRegEvento>2026-11-26T10:00:00-03:00</dhRegEvento>'
                '</infEvento></retEventoCTe></procEventoCTe>').encode()
        broken = cancel.replace(b'<cStat>135',b'<cStat>573')

        def collect(number, raw):
            self.responses.append({'total':1,'paginas':1,'pagina':1,
                'documentos':[{'nsu':number,'modelo':'57','xml':raw.decode()}]})
            result = self.sync.collect(self.cid,self.uid,self.target)
            self.assertEqual('completed',result['state'])
            while process(self.core.db):
                pass

        collect(1,cancel)
        with self.core.db.read() as conn:
            self.assertEqual('aguardando_xml',conn.execute('SELECT state FROM intake_files').fetchone()[0])
        collect(2,note)
        collect(3,broken)
        with self.core.db.read() as conn:
            states = [r[0] for r in conn.execute("SELECT state FROM intake_files WHERE layout='procEventoCTe' ORDER BY state")]
            self.assertEqual(['evento','revisao'],states)
            row = conn.execute("SELECT doc FROM rtc_rows WHERE role='cancelamento'").fetchone()
            self.assertEqual(key,row[0])
        self.assertEqual(3,self.cursor())
        self.assertEqual([],self.core.documents(self.cid))

    def test_connection_is_read_only_and_company_isolated(self):
        self.responses.append(self.page(1,1,1,4))
        result=self.client.post(self.scope('/integrations/nfstock/check'),json={'target':self.target})
        self.assertEqual(200,result.status_code,result.text)
        self.assertEqual([(0,1,False)],self.calls)
        self.assertEqual(0,self.cursor())
        with self.core.db.read() as conn:
            self.assertEqual(0,conn.execute('SELECT count(*) FROM intake_batches').fetchone()[0])
            row=conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=?',(self.cid,CONFIG)).fetchone()
            self.assertNotIn('fixture-bearer-123',row[0])
        self.activate(self.b['id'])
        path=self.scope('/integrations/nfstock',self.b['id'])
        self.assertFalse(self.client.get(path).json()['token_configured'])
        self.assertEqual(403,self.client.post(path+'/sync',json={'target':self.b['tax_id']}).status_code)

    def test_invalid_pagination_and_unrecoverable_page_do_not_advance_cursor(self):
        self.responses.extend([self.page(2,1,2,7),self.page(2,2,2,7)])
        r=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('partial','nfstock_pagination',0),(r['state'],r['error'],self.cursor()))
        self.responses.append(self.page(1,1,2,9))
        r=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('partial','nfstock_pagination',0),(r['state'],r['error'],self.cursor()))

    def test_reprocessing_keeps_original_and_checkpoint(self):
        self.raw=self.raw.replace(b'versao="4.00"',b'versao="0.01"',1)
        self.responses.append(self.page(1,1,1,4))
        self.sync.collect(self.cid,self.uid,self.target)
        process(self.core.db)
        pending=self.sync.public(self.cid,self.uid)['review']
        self.assertEqual(1,len(pending))
        protocol=pending[0]['protocol']
        self.assertEqual('fila',self.sync.reprocess(self.cid,self.uid,protocol)['state'])
        self.assertEqual(4,self.cursor())
        self.assertTrue(process(self.core.db))
        self.assertEqual(protocol,self.sync.public(self.cid,self.uid)['review'][0]['protocol'])
        with self.core.db.read() as conn:
            retained=conn.execute('SELECT raw FROM intake_batches WHERE protocol=?',(protocol,)).fetchone()[0]
        self.assertEqual(self.raw,bytes(retained))

    def test_inflight_sync_holds_lease(self):
        def fetch(*args,**kwargs):
            with self.assertRaises(DomainError) as second:
                self.sync.collect(self.cid,self.uid,self.target)
            self.assertEqual('nfstock_busy',second.exception.code)
            return self.page(0,0,0)
        self.sync.fetch=fetch
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'), 'Requires disposable PostgreSQL 17')
class PostgresNFStockTests(PostgresFixture,NFStockTests):
    pass
