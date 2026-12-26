"""Global NF-Stock and inline fiscal preview, without external calls or fiscal writes."""
import io
import re
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.assisted_store import BETA, PILOT, record
from app.core import DomainError
from app.nfstock import fetch_page, original
from tests import test_document_preview as previews
from tests import test_nfstock as legacy
from tests.test_postgres_operational import DSN, PostgresFixture

class NFStockGlobalTests(unittest.TestCase):
    setUpBase = legacy.NFStockTests.setUpBase
    tearDownBase = legacy.NFStockTests.tearDownBase
    create_company = legacy.NFStockTests.create_company
    activate = legacy.NFStockTests.activate
    scope = legacy.NFStockTests.scope
    setUp = legacy.NFStockTests.setUp
    tearDown = legacy.NFStockTests.tearDown
    fetch = legacy.NFStockTests.fetch
    page = legacy.NFStockTests.page
    cursor = legacy.NFStockTests.cursor
    def global_settings(self, token='fixture-bearer-123', **fields):
        current = self.client.get('/api/nfstock-global').json()
        result = self.client.post('/api/nfstock-global',json={
            'crm':'52','token':token,'interval_minutes':10,'enabled':True,
            'default_active':True,'revision':current['revision'],**fields})
        self.assertEqual(result.status_code,200,result.text)
        self.assertNotIn('fixture-bearer-123',result.text)
        return result.json()

    def link(self, company=None, enabled=True):
        company = company or self.a
        self.activate(company['id'])
        response = self.client.post(f"/api/companies/{company['id']}/integrations/nfstock/settings",
                                    json={'enabled':enabled,'targets':[company['tax_id']]})
        self.assertEqual(200,response.status_code,response.text)
        return response.json()

    def test_global_account_preserves_legacy_cursor_and_enables_other_company_explicitly(self):
        self.responses.append(self.page(1,1,1,7))
        self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(7,self.cursor())
        other=self.create_company('NFSTOCKGLOBAL','000000000007')
        self.assertEqual(60,self.client.get('/api/nfstock-global').json()['interval_minutes'])
        self.global_settings()
        self.assertEqual(7,self.cursor())
        self.assertEqual([],self.sync.due())
        self.assertFalse(self.sync.public(self.cid,self.uid)['company_linked'])
        self.assertFalse(self.sync.public(other['id'],self.uid)['company_linked'])
        with self.assertRaises(DomainError) as unreviewed:
            self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual('nfstock_disabled',unreviewed.exception.code)
        self.assertEqual(7,self.link()['states'][self.target]['cursor'])
        self.assertEqual(0,self.link(other)['states'][other['tax_id']]['cursor'])
        fetch=self.sync.fetch
        def fetch_other(crm,target,token,cursor,page,xml=True):
            self.assertEqual(('000052',other['tax_id'],'fixture-bearer-123',0),(crm,target,token,cursor))
            return self.page(0,0,0)
        self.sync.fetch=fetch_other
        self.assertTrue(self.sync.check(other['id'],self.uid,other['tax_id'])['connected'])
        self.sync.fetch=fetch
        with self.assertRaises(DomainError):
            self.sync.check(other['id'],self.uid,self.target)
        self.link(other, enabled=False)
        self.assertEqual([],[job for job in self.sync.due() if job[0] == other['id']])
        with self.assertRaises(DomainError) as paused:
            self.sync.check(other['id'],self.uid,other['tax_id'])
        self.assertEqual('nfstock_disabled',paused.exception.code)
        self.assertEqual(7,self.cursor())
        with self.assertRaises(DomainError) as denied:
            self.sync.global_public(-1)
        self.assertEqual(403,denied.exception.status)
        self.global_settings(token='',enabled=False)
        self.assertEqual([],self.sync.due())
        self.assertEqual(7,self.cursor())

    def test_historical_fetch_does_not_archive_after_global_pause_and_resumes(self):
        self.global_settings()
        self.link()
        self.responses.append(self.page(1,1,1,7))
        self.sync.collect(self.cid,self.uid,self.target)
        url=self.scope('/integrations/nfstock/ranges')
        job=self.client.post(url,json=dict(target=self.target,mode='nsu',start='8',end='8')).json()
        calls=[]
        def lookup(crm,target,token,ref):
            calls.append(ref)
            if len(calls)==1:
                self.global_settings(token='',enabled=False)
            return dict(nsu=int(ref),modelo='55',
                        xml=self.raw.decode().replace('</nfeProc>','<!-- historical -->'+'</nfeProc>'))
        self.sync.ranges.fetch_nsu=lookup
        self.sync.ranges.step(self.cid,self.target)
        blocked=self.client.get(url).json()[0]
        self.assertEqual(('paused',0,'8',7),
                         (blocked['state'],blocked['archive_count'],blocked['position'],self.cursor()))
        with self.core.db.read() as conn:
            self.assertEqual(1,conn.execute("SELECT count(*) FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])
        self.global_settings(token='',enabled=True)
        self.assertEqual(200,self.client.post(url+'/'+job['id']+'/resume',json={'target':self.target}).status_code)
        self.sync.ranges.step(self.cid,self.target)
        done=self.client.get(url).json()[0]
        self.assertEqual(('completed',1,7),(done['state'],done['archive_count'],self.cursor()))
        self.assertEqual(['8','8'],calls)

    def test_global_cadence_and_account_backoff(self):
        self.global_settings()
        self.link()
        other=self.create_company('NFSTOCKBACKOFF','000000000007')
        self.link(other)
        self.responses.append(self.page(1,1,1,12))
        self.sync.collect(self.cid,self.uid,self.target)
        second = (other['id'],self.uid,other['tax_id'])
        self.assertEqual([second],self.sync.due())
        self.clock+=600
        self.assertCountEqual([(self.cid,self.uid,self.target),second],self.sync.due())
        limited=DomainError('Limite',429,'nfstock_rate_limit')
        limited.wait=92
        self.responses.append(limited)
        self.sync.collect(self.cid,self.uid,self.target)
        with self.assertRaises(DomainError) as denied:
            self.sync.check(self.cid,self.uid,self.target)
        self.assertEqual(429,denied.exception.status)
        self.assertEqual([],self.sync.due())
        with self.assertRaises(DomainError) as shared:
            self.sync.check(*second)
        self.assertEqual(429,shared.exception.status)
        self.assertEqual(12,self.cursor())
        self.assertEqual(0,self.sync.public(other['id'],self.uid)['states'][other['tax_id']]['cursor'])
        self.assertEqual(2,len(self.calls))
        self.clock+=91
        self.assertEqual([],self.sync.due())
        self.clock+=1
        self.assertCountEqual([(self.cid,self.uid,self.target),second],self.sync.due())

    def test_full_company_load_resumes_through_1025_distinct_originals(self):
        from app.nfstock import PAGES_PER_PASS
        self.global_settings()
        self.link()
        self.client.post(self.scope('/integrations/nfstock/settings'),json={
            'credential_mode':'office','enabled':True,'targets':[self.target],'interval_override':0}).raise_for_status()
        self.responses.append(self.page(1,1,1,700))
        self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual([],self.sync.due())
        url = self.scope('/integrations/nfstock/sync-all')
        self.assertEqual(202,self.client.post(url).status_code)
        for page in range(1,42):
            data = self.page(41,page,1025,*range((page-1)*25+1,page*25+1))
            for item in data['documentos']:
                item['xml'] = self.raw.decode().replace('</nfeProc>',f"<!-- {item['nsu']} --></nfeProc>")
            self.responses.append(data)
        for chunk in range(7):
            self.assertEqual([(self.cid,self.uid,self.target)],self.sync.due())
            result = self.sync.collect(self.cid,self.uid,self.target)
            if chunk < 6:
                self.assertEqual(('continuing',700),(result['state'],self.cursor()))
                # A repeated click must not restart an active scan.
                if chunk==0:
                    self.assertEqual(202,self.client.post(url).status_code)
                    self.assertEqual(PAGES_PER_PASS*25,self.sync.public(self.cid,self.uid)['states'][self.target]['sync']['scanned'])
        self.assertEqual(('completed',1025,1025),(result['state'],result['scanned'],self.cursor()))
        self.assertEqual(list(range(1,42)),[p for _,p,_ in self.calls[1:]])
        self.assertTrue(all(start==0 for start,_,_ in self.calls))
        self.assertEqual([],self.sync.due())
        with self.core.db.read() as conn:
            self.assertEqual(1026,conn.execute("SELECT count(*) FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])
            self.assertEqual(0,conn.execute("SELECT count(*) FROM operations WHERE scope LIKE 'nfstock-scan:%'").fetchone()[0])

    def test_national_nfse_from_nfstock_can_preview_without_auto_posting(self):
        from app.intake import process
        self.global_settings()
        self.link()
        raw=(Path(__file__).parent/'fixtures/danfse_synthetic.xml').read_bytes()
        raw=raw.replace(b'<NFSe xmlns=',b'<NFSe versao="1.01" xmlns=')
        raw=raw.replace(b'11222333000181', self.target.encode()).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
        document=re.search(rb'Id="NFS([^"]+)"',raw)[1].decode()
        self.responses.append({'total':1,'paginas':1,'pagina':1,
            'documentos':[{'nsu':21,'modelo':'NFS-e','xml':raw.decode()}]})
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        self.assertTrue(process(self.core.db))
        from app.reception_posting import PENDING
        with self.core.db.read() as conn:
            self.assertEqual(0,conn.execute('SELECT count(*) FROM operations WHERE company_id=? AND scope=?',
                (self.cid,PENDING)).fetchone()[0])
        with self.core.db.read() as conn:
            self.assertEqual('concluido',conn.execute("SELECT state FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])
        result=self.client.get(self.scope('/assisted/document-auxiliary'),params={'env':BETA,'doc':document})
        self.assertEqual(200,result.status_code,result.text[:300] if result.status_code!=200 else '')
        self.assertIn('DANFSe',result.headers['x-document-renderer'])
        self.assertGreaterEqual(len(PdfReader(io.BytesIO(result.content)).pages),1)
        self.assertEqual([],self.core.documents(self.cid))

    def test_http_timeout_is_independent_of_schedule_and_retry_after_is_preserved(self):
        refused=HTTPError('https://fixture.invalid',429,'Limite',{'Retry-After':'90000'},None)
        with patch('app.nfstock.build_opener') as opener:
            opener.return_value.open.side_effect=refused
            with self.assertRaises(DomainError) as failure:
                fetch_page('000052',self.target,'fixture',0,1)
        self.assertEqual(10,opener.return_value.open.call_args.kwargs['timeout'])
        self.assertEqual(90000,failure.exception.wait)

    def test_global_config_is_admin_only_and_national_nfse_is_admitted(self):
        user=self.client.post('/api/users',json={'username':'nfstock-local','password':'Senha-ficticia-123!',
            'role':'custom','company_ids':[self.cid],
            'permissions':[{'company_id':self.cid,'routine':'system.integrations','action':'create','effect':'allow'}]})
        self.assertIn(user.status_code,(200,201),user.text)
        local=TestClient(self.app)
        self.addCleanup(local.close)
        login=local.post('/api/login',json={'username':'nfstock-local','password':'Senha-ficticia-123!'})
        self.assertEqual(200,login.status_code,login.text)
        self.assertEqual(403,local.get('/api/nfstock-global').status_code)
        xml=(Path(__file__).parent/'fixtures/danfse_synthetic.xml').read_bytes()
        self.assertEqual((19,xml),original({'nsu':19,'modelo':'NFS-e','xml':xml.decode()},0))
        municipal=b'<CompNfse xmlns="http://www.abrasf.org.br/nfse.xsd"/>'
        self.responses.append({'total':1,'paginas':1,'pagina':1,
            'documentos':[{'nsu':20,'modelo':'NFS-e','xml':municipal.decode()}]})
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        from app.intake import process
        self.assertTrue(process(self.core.db))
        with self.core.db.read() as conn:
            self.assertEqual('revisao',conn.execute("SELECT state FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])

    def test_company_override_restores_cursor_and_preserves_other_company_and_account_backoff(self):
        self.global_settings()
        self.link()
        other = self.create_company('NFSTOCKOWN','000000000007')
        self.link(other)
        self.activate(self.cid)
        url = self.scope('/integrations/nfstock/settings')
        def configure(mode='office', **kw):
            data = {'credential_mode':mode, 'enabled':True, 'targets':[self.target], **kw}
            response = self.client.post(url,json=data)
            self.assertEqual(200,response.status_code,response.text)
            return response.json()
        self.responses.append(self.page(1,1,1,31))
        self.sync.collect(self.cid,self.uid,self.target)
        data = configure(interval_override=0)
        self.assertEqual(('office',0,31),(data['credential_mode'],data['interval_minutes'],self.cursor()))
        self.assertEqual([other['id']],[task[0] for task in self.sync.due()])
        data = configure('company',crm='99',token='own-fixture',interval_override=10)
        self.assertEqual(0,self.cursor())
        self.assertNotIn('own-fixture',str(data))
        def own_fetch(crm,target,token,cursor,page,xml=True):
            self.assertEqual(('000099',self.target,'own-fixture'),(crm,target,token))
            return self.page(1,1,1,15)
        self.sync.fetch = own_fetch
        self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(15,self.cursor())
        self.assertEqual(31,configure(interval_override=None)['states'][self.target]['cursor'])
        self.assertEqual(15,configure('company',crm='99',token='')['states'][self.target]['cursor'])
        limited = DomainError('Limite',429,'nfstock_rate_limit')
        limited.wait = 120
        def reject(*args,**kwargs):
            raise limited
        self.sync.fetch=reject
        self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual([other['id']], [task[0] for task in self.sync.due()])
        self.assertEqual(10,self.sync.public(other['id'],self.uid)['interval_minutes'])
        self.assertEqual(409,self.client.post(url,json={'revision':['antiga',''], 'targets':[]}).status_code)

    def test_global_rotation_and_conflict(self):
        saved=self.global_settings()
        self.link()
        self.global_settings(token='new-bearer-fixture')
        conflict=self.client.post('/api/nfstock-global',json={
            'crm':'52','token':'','interval_minutes':10,'enabled':True,'default_active':True,'revision':saved['revision']})
        self.assertEqual(409,conflict.status_code)
        def fetch(crm,target,token,cursor,page,xml=True):
            self.assertEqual(('000052',self.target,'new-bearer-fixture'),(crm,target,token))
            return self.page(0,0,0)
        self.sync.fetch=fetch
        self.assertTrue(self.sync.check(self.cid,self.uid,self.target)['connected'])

class AssistedPreviewTests(unittest.TestCase):
    setUp = previews.base.CoreApiTests.setUp
    tearDown = previews.base.CoreApiTests.tearDown
    create_company = previews.base.CoreApiTests.create_company
    activate = previews.base.CoreApiTests.activate
    scope = previews.base.CoreApiTests.scope
    def source(self, doc, raw, env=BETA, role='recebido'):
        with self.core.db.transaction() as conn:
            record(conn,self.a['id'],env,'xml',raw,'Fixture','teste','',
                   [('2026-11',doc,role,doc,'',{})])

    def auxiliary(self, doc, env=BETA, cid=None):
        path=f"/api/companies/{cid or self.a['id']}/assisted/document-auxiliary"
        return self.client.get(path,params={'env':env,'doc':doc})

    def test_four_renderers_use_original_without_bookkeeping(self):
        for fixture, tag in [('auditor_demo','infNFe'),('auditor_nfce','infNFe'),('auditor_cte','infCte')]:
            with self.subTest(fixture=fixture):
                raw=previews.synthetic_xml(fixture,self.a['tax_id']).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
                doc=re.search(rb'<'+tag.encode()+rb'[^>]+Id="(?:NFe|CTe)([^"]+)"',raw)[1].decode()
                self.source(doc,raw)
                result=self.auxiliary(doc)
                self.assertEqual(result.status_code,200,result.text[:200] if result.status_code!=200 else '')
                self.assertEqual(result.headers['cache-control'],'no-store')
                self.assertGreaterEqual(len(PdfReader(io.BytesIO(result.content)).pages),1)
        raw=(Path(__file__).parent/'fixtures/danfse_synthetic.xml').read_bytes().replace(b'<NFSe xmlns=',b'<NFSe versao="1.00" xmlns=')
        doc=re.search(rb'Id="NFS([^"]+)"',raw)[1].decode()
        self.source(doc,raw,PILOT)
        result=self.auxiliary(doc,PILOT)
        self.assertEqual(200,result.status_code,result.text[:200] if result.status_code!=200 else '')
        self.assertIn('DANFSe',result.headers['x-document-renderer'])
        self.assertGreaterEqual(len(PdfReader(io.BytesIO(result.content)).pages),1)
        self.assertEqual(422,self.auxiliary(doc).status_code)
        self.assertEqual(422,self.auxiliary(doc,PILOT,cid=self.b['id']).status_code)
        self.assertEqual([],self.core.documents(self.a['id']))

    def test_two_sources_prefer_adn_preserve_history_and_count_once(self):
        from app.assisted_panel import panel,history
        from app.core import digest
        raw=(Path(__file__).parent/'fixtures/danfse_synthetic.xml').read_bytes().replace(b'<NFSe xmlns=',b'<NFSe versao="1.00" xmlns=')
        doc=re.search(rb'Id="NFS([^"]+)"',raw)[1].decode()
        relay=raw.replace(b'><',b'> <')+b'\n'
        cid=self.a['id']
        with self.core.db.transaction() as c:
            for origin,xml,value in [('NF-Stock',relay,999),('ADN',raw,43)]:
                record(c,cid,PILOT,'xml',xml,origin,'teste','',[
                    ('2026-11',doc,'recebido',doc,'',{'number':'701','cbs':value,'ibs':5})])
            summary=panel(c,cid,PILOT,'2026-11')
            self.assertEqual(1,summary['count'])
            self.assertEqual(1,summary['totals']['multiple_sources'])
            self.assertEqual(43,summary['rows'][0]['xml_cbs'])
            self.assertEqual(2,len(history(c,cid,PILOT,doc)))
        response=self.auxiliary(doc,PILOT)
        self.assertEqual(200,response.status_code,response.text[:80] if response.status_code!=200 else '')
        self.assertEqual(digest(raw),response.headers['x-source-sha256'])
        self.assertEqual([],self.core.documents(cid))

    def test_svrs_queue_is_scoped_to_bahia_issuer_ten_at_a_time_and_matches_attachment(self):
        from app.core import digest
        cid=self.a['id']
        unit=self.a['tax_id']
        key=lambda n:'292601'+unit+'65001'+str(n).zfill(19)
        with self.core.db.transaction() as c:
            rows=[('2026-01',key(n),'debito',key(n),'',{}) for n in range(12)]
            rows.extend([('2026-01','352601'+key(1)[6:],'debito','other-uf','',{}),
                         ('2026-01','292601'+'0'*14+key(1)[20:],'debito','other-company','',{})])
            record(c,cid,BETA,'debito',b'fixture-returns','API RFB','fixture','',rows)
        url=self.scope('/fiscal-sources')
        query={'source':'svrs','period':'2026-01'}
        listed=self.client.get(url,params=query)
        self.assertEqual(200,listed.status_code,listed.text)
        self.assertEqual([key(n) for n in range(10)],[r['doc'] for r in listed.json()['rows']])
        self.assertEqual(2,len(self.client.get(url,params={**query,'offset':10}).json()['rows']))
        raw=previews.synthetic_xml('auditor_nfce',unit).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
        old=re.search(rb'Id="NFe([^"]+)"',raw)[1]
        raw=raw.replace(old,key(1).encode())
        attach=lambda n,content:self.client.post(url+'/svrs/'+key(n)+'?period=2026-01',content=content,headers={'Content-Type':'application/xml'})
        self.assertEqual(422,attach(2,raw).status_code)
        self.assertEqual(422,attach(1,raw.replace(b'<tpAmb>1',b'<tpAmb>2')).status_code)
        success=attach(1,raw)
        self.assertEqual(200,success.status_code,success.text)
        self.assertEqual(success.json(),attach(1,raw).json())
        row=self.client.get(url,params={**query,'q':key(1)}).json()['rows'][0]
        self.assertEqual(digest(raw),row['xml_hash'])
        self.assertFalse(row['already_booked'])
        preview=self.client.post(url+'/preview',json={'keys':[key(1),key(1)],**query})
        self.assertEqual(200,preview.status_code,preview.text[:200])
        self.assertEqual(1,len(preview.json()['documents']))
        self.assertFalse(self.core.documents(cid))

    def test_company_reform_credentials_preserve_secrets_and_environment(self):
        env='?env='+BETA
        other=self.b['id']
        path=self.scope('/assisted/ibs/settings',other)
        callback=f'https://office.example/integrations/v1/companies/{other}/assisted/ibs/{BETA}'
        data={'version':0,'client_secret':'synthetic-private','client_id':'synthetic-id',
              'token_contrib':'x'*32,'registration_url':'https://api.example.gov.br/habilitar',
              'download_template':'https://api.example.gov.br/arquivos/{idArq}','webhook_url':callback}
        res=self.client.put(path+env,json=data)
        self.assertEqual(200,res.status_code,res.text)
        for secret in ('client_id','client_secret','token_contrib'):
            self.assertNotIn(secret,res.json())
        self.assertFalse(self.client.get(path+'?env='+PILOT).json()['configured'])
        self.assertFalse(self.client.get(self.scope('/assisted/ibs/settings')+env).json()['configured'])
        self.assertEqual(409,self.client.put(path+env,json=data).status_code)
        body={**res.json(),'client_id':'','client_secret':'','token_contrib':''}
        update=self.client.put(path+env,json=body)
        self.assertEqual(200,update.status_code,update.text)
        from app.assisted_ibs_settings import effective
        with self.core.db.read() as c:
            self.assertEqual(data['client_secret'],effective(self.core.db,c,other,BETA)['client_secret'])
        cbs=self.scope('/assisted/settings',other)
        cbsdata={'version':0,'client_id':'synthetic-cbs','client_secret':'synthetic-cbs-secret','consumer':'00000000000',
                 'download_hosts':['dados.example'],'services':[],'interval':8}
        result=self.client.put(cbs+env,json=cbsdata)
        self.assertEqual(200,result.status_code,result.text)
        self.assertNotIn('synthetic-cbs',result.text)
        self.assertEqual(200,self.client.put(cbs+env,json={**result.json(),'interval':0}).status_code)
        self.assertFalse(self.client.get(cbs+'?env='+PILOT).json()['configured'])

    def test_xml_with_divergent_environment_or_integrity_is_rejected(self):
        raw=previews.synthetic_xml('auditor_demo',self.a['tax_id'])
        doc=re.search(rb'Id="NFe([^"]+)"',raw)[1].decode()
        self.source(doc,raw,BETA)
        result=self.auxiliary(doc)
        self.assertEqual(422,result.status_code)
        self.assertIn('ambiente',result.json()['detail'])
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE rtc_files SET raw=? WHERE company_id=? AND env=?",
                         (raw.replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>'),self.a['id'],BETA))
        result=self.auxiliary(doc)
        self.assertEqual(422,result.status_code)
        self.assertIn('íntegro',result.json()['detail'])

    def test_events_and_invalid_files_do_not_render(self):
        doc='1'*44
        self.source(doc,b'<evento/>',role='cancelamento')
        self.assertEqual(422,self.auxiliary(doc).status_code)
        self.source(doc,b'<nfe1/>')
        self.source(doc,b'<nfe2/>')
        self.assertEqual(422,self.auxiliary(doc).status_code)

@unittest.skipUnless(DSN,'Requires disposable PostgreSQL 17')
class PostgresNFStockGlobalTests(PostgresFixture,NFStockGlobalTests):
    pass


@unittest.skipUnless(DSN,'Requires disposable PostgreSQL 17')
class PostgresAssistedPreviewTests(PostgresFixture,AssistedPreviewTests):
    pass
