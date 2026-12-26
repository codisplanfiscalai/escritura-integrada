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
        self.responses.append(self.page(2,2,2,8))
        complete=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('completed',8),(complete['state'],self.cursor()))
        self.assertEqual([(0,1,True),(0,2,True),(0,2,True)],self.calls)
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


    def test_novidades_rejects_confirmed_nsu_and_restarts_without_skipping(self):
        self.responses.append(self.page(1,1,1,7))
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        self.responses.append(self.page(1,1,2,7,8))
        rejected=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('failed','nfstock_pagination',7,0),
                         (rejected['state'],rejected['error'],self.cursor(),rejected['queued']))
        self.responses.append(self.page(1,1,1,8))
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        self.assertEqual(8,self.cursor())
        self.assertEqual([(0,1,True),(7,1,True),(7,1,True)],self.calls)

    def test_historical_restart_detects_changed_page_with_same_count_and_pending_key(self):
        import re
        from app.nfstock_ranges import RangeJobs
        url=self.scope('/integrations/nfstock/ranges')
        key=re.search(rb'Id="NFe([^"]+)"',self.raw)[1].decode()
        other=key[:-1]+('1' if key[-1]!='1' else '2')
        changed=key[:-1]+('3' if key[-1]!='3' else '4')
        keys=[key,other]
        def listing(crm,target,token,job):
            items=[{'chave':k,'emissao':'2026-01-01','status':'Autorizada'} for k in keys] if job['model']==0 else []
            return dict(total=len(items),paginas=int(bool(items)),pagina=1,documentos=items)
        refs=[]
        def detail(crm,target,token,ref):
            refs.append(ref)
            return dict(chave=ref,modelo='55',xml=self.raw.replace(key.encode(),ref.encode()).decode())
        self.responses.append(self.page(1,1,1,7))
        self.sync.collect(self.cid,self.uid,self.target)
        job=self.client.post(url,json=dict(target=self.target,mode='dates',start='2026-01-01',end='2026-01-31')).json()
        ranges=self.sync.ranges
        ranges.fetch_page,ranges.fetch_key=listing,detail
        ranges.step(self.cid,self.target)
        ranges.step(self.cid,self.target)
        self.assertEqual([key],refs)
        # A fresh worker finds an altered first item, although count and pending
        # key still appear to match. Do not download or mark the window done.
        keys[0]=changed
        resumed=RangeJobs(self.sync)
        self.sync.ranges=resumed
        resumed.fetch_page,resumed.fetch_key=listing,detail
        resumed.step(self.cid,self.target)
        blocked=self.client.get(url).json()[0]
        self.assertEqual(('paused',1,7),(blocked['state'],blocked['archive_count'],self.cursor()))
        self.assertEqual([key],refs)
        self.assertEqual(404,self.client.get(url+'/'+job['id']+'/originals.zip').status_code)
        self.assertEqual(200,self.client.post(url+'/'+job['id']+'/resume',json={'target':self.target}).status_code)
        for _ in range(8):
            resumed.step(self.cid,self.target)
        done=self.client.get(url).json()[0]
        self.assertEqual(('completed',3,7),(done['state'],done['archive_count'],self.cursor()))
        self.assertEqual([key,changed,other],refs)

    def test_cancellation_reference_without_link_pauses_before_completion_and_recovers(self):
        import re
        from app.nfstock_ranges import MODELS
        raw=synthetic_xml('auditor_cte',self.target)
        key=re.search(rb'Id="CTe([^"]+)"',raw)[1].decode()
        event=('<procEventoCTe xmlns="http://www.portalfiscal.inf.br/cte"><eventoCTe><infEvento>'
               f'<chCTe>{key}</chCTe><tpEvento>110111</tpEvento></infEvento></eventoCTe></procEventoCTe>').encode()
        link='https://storage.example/'
        published=False
        def listing(crm,t,token,job):
            reference={'emissao':'2026-01-02'}
            if published: reference['url_download']=link+'event'
            items=[{'chave':key,'emissao':job['position'],'url_download':link+'note',
                    'status':'Cancelado','evento_cancelamento':reference}] if MODELS[job['model']]=='cte' else []
            return dict(total=len(items),pagina=1,paginas=int(bool(items)),documentos=items)
        self.sync.ranges.fetch_page=listing
        self.sync.fetch_xml=lambda uri,*args:{link+'note':raw,link+'event':event}[uri]
        url=self.scope('/integrations/nfstock/ranges')
        job=self.client.post(url,json=dict(target=self.target,mode='dates',start='2026-01-01',end='2026-01-31')).json()
        for _ in range(5): self.sync.ranges.step(self.cid,self.target)
        pending=self.client.get(url).json()[0]
        self.assertEqual(('paused',1,0),(pending['state'],pending['archive_count'],self.cursor()))
        self.assertEqual(404,self.client.get(url+'/'+job['id']+'/originals.zip').status_code)
        published=True
        self.assertEqual(200,self.client.post(url+'/'+job['id']+'/resume',json={'target':self.target}).status_code)
        for _ in range(3): self.sync.ranges.step(self.cid,self.target)
        done=self.client.get(url).json()[0]
        self.assertEqual(('completed',2,0),(done['state'],done['archive_count'],self.cursor()))
        with self.core.db.read() as conn:
            self.assertEqual({raw,event},{bytes(r[0]) for r in conn.execute("SELECT raw FROM intake_batches WHERE origin='NF-Stock'")})

    def test_historical_dates_cross_year_rate_limit_restart_and_cursor(self):
        import re
        from datetime import date, timedelta
        from app.nfstock_ranges import RangeJobs, MODELS, window_end
        ranges=self.sync.ranges
        url=self.scope('/integrations/nfstock/ranges')
        key=re.search(rb'Id="NFe([^"]+)"',self.raw)[1].decode()
        windows=[]
        def listing(crm,target,token,job):
            windows.append((job['position'],window_end(job['position'],job['end']),MODELS[job['model']]))
            items=[{'chave':key,'emissao':job['position']}] if (job['position'],job['model'])==('2025-12-15',0) else []
            return {'total':len(items),'paginas':len(items),'pagina':1,'documentos':items}
        attempts=[]
        def detail(crm,target,token,ref):
            attempts.append(ref)
            if len(attempts)==1:
                error=DomainError('Aguarde.',429)
                error.wait=95
                raise error
            return {'nsu':8,'modelo':'55','chave':ref,'xml':self.raw.decode()}
        ranges.fetch_page=listing
        ranges.fetch_key=detail
        self.responses.append(self.page(1,1,1,7))
        self.sync.collect(self.cid,self.uid,self.target)
        body={'target':self.target,'mode':'dates','start':'2025-12-15','end':'2027-01-08'}
        first=self.client.post(url,json=body)
        self.assertEqual(202,first.status_code,first.text)
        self.assertEqual(first.json()['id'],self.client.post(url,json=body).json()['id'])
        self.assertEqual(409,self.client.post(url,json={**body,'end':'2027-01-09'}).status_code)
        ranges.step(self.cid,self.target)
        ranges.step(self.cid,self.target)
        self.assertEqual('waiting',self.client.get(url).json()[0]['state'])
        self.assertEqual(7,self.cursor())
        # Another worker picks up the persisted, unfinished page after Retry-After.
        resumed=RangeJobs(self.sync)
        resumed.fetch_page,resumed.fetch_key=listing,detail
        resumed.step(self.cid,self.target)
        self.assertEqual(1,len(attempts))
        self.clock+=96
        for _ in range(32):
            resumed.step(self.cid,self.target)
        final=self.client.get(url).json()[0]
        self.assertEqual(('completed',1,7),(final['state'],final['processed'],self.cursor()))
        self.assertEqual([key,key],attempts)
        for model in MODELS:
            spans=list(dict.fromkeys((a,b) for a,b,m in windows if m==model))
            self.assertEqual((body['start'],body['end']),(spans[0][0],spans[-1][1]))
            for i,(a,b) in enumerate(spans):
                self.assertLess((date.fromisoformat(b)-date.fromisoformat(a)).days,90)
                if i:
                    self.assertEqual(date.fromisoformat(spans[i-1][1])+timedelta(days=1),date.fromisoformat(a))
        with self.core.db.read() as c:
            self.assertEqual(1,c.execute("SELECT count(*) FROM intake_batches WHERE origin='NF-Stock'").fetchone()[0])

    def test_nsu_range_precision_missing_document_pause_and_resume(self):
        base_nsu=9007199254740993
        url=self.scope('/integrations/nfstock/ranges')
        body={'target':self.target,'mode':'nsu','start':str(base_nsu),'end':str(base_nsu+2)}
        for bad in ({'end':'0'},{'mode':'dates','start':'2026-11-31','end':'2027-01-01'},{'end':'9223372036854775808'}):
            self.assertEqual(422,self.client.post(url,json={**body,**bad}).status_code)
        calls=[]
        def fetch(crm,target,token,n):
            n=int(n);calls.append(n)
            if n==base_nsu: return None
            if len(calls)==2: return {'nsu':0}
            return {'nsu':n,'modelo':'55','xml':self.raw.decode()}
        self.sync.ranges.fetch_nsu=fetch
        job=self.client.post(url,json=body).json()
        for _ in range(3):self.sync.ranges.step(self.cid,self.target)
        paused=self.client.get(url).json()[0]
        self.assertEqual(('paused',str(base_nsu+1)),(paused['state'],paused['position']))
        self.assertEqual(200,self.client.post(url+'/'+job['id']+'/resume',json={'target':self.target}).status_code)
        for _ in range(2):self.sync.ranges.step(self.cid,self.target)
        final=self.client.get(url).json()[0]
        self.assertEqual(('completed',1,2,0),(final['state'],final['missing'],final['processed'],self.cursor()))
        self.assertEqual([base_nsu,base_nsu+1,base_nsu+1,base_nsu+2],calls)

    def test_historical_pagination_above_one_thousand_and_repeated_keys(self):
        from app.nfstock_ranges import SCOPE, record
        ranges=self.sync.ranges
        payload={'mode':'dates','start':'2026-01-01','end':'2026-01-01'}
        job=ranges.start(self.cid,self.uid,self.target,payload)
        with self.core.db.transaction() as c:
            saved=record(c,self.cid,SCOPE,self.target)
            for page in range(1,42):
                items=[{'chave':str(n),'emissao':'2026-01-01'} for n in range((page-1)*25+1,min(page*25,1001)+1)]
                response={'total':1001,'paginas':41,'pagina':page,'documentos':items}
                ranges.stage_page(c,self.cid,saved,response)
                saved['pending']=[]  # Pagination contract in isolation; original delivery exercised above.
                ranges.next_page(c,self.cid,saved)
            self.assertEqual((1,1),(saved['model'],saved['page']))
            response={'total':2,'paginas':2,'pagina':1,'documentos':[{'chave':'1','emissao':'2026-01-01'}]}
            ranges.stage_page(c,self.cid,saved,response)
            saved['pending']=[];ranges.next_page(c,self.cid,saved)
            with self.assertRaisesRegex(DomainError,'repetida'):
                ranges.stage_page(c,self.cid,saved,{**response,'pagina':2})
        ranges.change(self.cid,self.uid,self.target,job['id'],'cancel')
        self.assertEqual('cancelled',self.sync.public(self.cid,self.uid)['ranges'][0]['state'])

    def test_range_zip_preserves_originals_and_previous_runs_without_new_queries(self):
        from hashlib import sha256
        from io import BytesIO
        from zipfile import ZipFile
        url=self.scope('/integrations/nfstock/ranges')
        raws={1:self.raw,2:self.raw,3:self.raw.replace(b'</nfeProc>',b'\n</nfeProc>')}
        calls=[]
        def fetch(crm,target,token,nsu):
            calls.append(int(nsu))
            return {'nsu':int(nsu),'xml':raws[int(nsu)].decode(),'modelo':'55'}
        self.sync.ranges.fetch_nsu=fetch
        def start(a,b):
            r=self.client.post(url,json={'target':self.target,'mode':'nsu','start':str(a),'end':str(b)})
            self.assertEqual(202,r.status_code,r.text)
            return r.json()['id']
        first=start(1,3)
        link=url+'/'+first+'/originals.zip'
        self.assertEqual(404,self.client.get(link).status_code)
        for _ in range(3):self.sync.ranges.step(self.cid,self.target)
        second=start(3,3)
        self.sync.ranges.step(self.cid,self.target)
        hist=self.client.get(url+'/archives').json()['rows']
        self.assertEqual({first:2,second:1},{r['id']:r['archive_count'] for r in hist})
        for run,expected in ((first,[raws[1],raws[3]]),(second,[raws[3]]),(first,[raws[1],raws[3]])):
            res=self.client.get(url+'/'+run+'/originals.zip')
            self.assertEqual(200,res.status_code,res.text[:100] if res.status_code!=200 else '')
            self.assertIn('attachment',res.headers['Content-Disposition'])
            with ZipFile(BytesIO(res.content)) as z:
                self.assertIsNone(z.testzip())
                self.assertCountEqual(expected,[z.read(name) for name in z.namelist()])
        self.assertEqual([1,2,3,3],calls)
        self.activate(self.b['id'])
        other=self.scope('/integrations/nfstock/ranges',self.b['id'])
        self.assertEqual(404,self.client.get(other+'/'+first+'/originals.zip').status_code)
        self.assertEqual([],self.client.get(other+'/archives').json()['rows'])
        self.activate(self.cid)
        with self.core.db.transaction() as c:
            c.execute('DELETE FROM intake_batches WHERE company_id=? AND sha=?',
                      (self.cid,sha256(raws[3]).hexdigest()))
        self.assertEqual(409,self.client.get(link).status_code)

    def test_nfce_key_queue_import_rfb_retrieval_and_original_download(self):
        import io
        import re
        import zipfile
        from app.assisted_store import BETA, record
        url=self.scope('/fiscal-sources')
        def key(serial,unit=None):
            base='292601'+(unit or self.target)+'65001'+str(serial).zfill(18)
            rem=sum((ord(c)-48)*(i%8+2) for i,c in enumerate(reversed(base)))%11
            return base+str(11-rem if rem>1 else 0)
        first,second=key(1),key(2)
        invalid=first[:-1]+str((int(first[-1])+1)%10)
        body={'period':'2026-01','source':'txt','text':'\ufeff'+first+'\r\n'+second+';'+first+'\n'+invalid+'\n'+key(3,self.b['tax_id'])}
        added=self.client.post(url+'/svrs-keys',json=body)
        self.assertEqual(200,added.status_code,added.text)
        self.assertEqual((2,1,2),(added.json()['added'],added.json()['duplicates'],added.json()['invalid_count']))
        self.assertEqual(0,self.client.post(url+'/svrs-keys',json=body).json()['added'])
        with self.core.db.transaction() as c:
            record(c,self.cid,BETA,'debito',b'official-fixture','API RFB','fixture','',
                   [('2026-01',first,'debito',first,'',{})])
        query={'source':'svrs','period':'2026-01'}
        listed=self.client.get(url,params=query).json()['rows']
        self.assertEqual([first,second],[r['doc'] for r in listed])
        self.assertEqual(('txt',True),(listed[0]['entered_via'],bool(listed[0]['from_receita'])))
        self.assertEqual([],self.client.get(url,params={**query,'period':'2026-02'}).json()['rows'])
        raw=synthetic_xml('auditor_nfce',self.target).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
        old=re.search(rb'Id="NFe([^"]+)"',raw)[1]
        raw=raw.replace(old,first.encode())
        get=lambda k:self.client.get(url+'/svrs/'+k+'/original',params=query)
        self.assertEqual(422,get(first).status_code)
        lookup=url+'/svrs/'+first+'/nfstock?period=2026-01'
        self.sync.ranges.fetch_key=lambda *args:{'chave':first,'nsu':9,'modelo':'65','xml':raw.replace(first.encode(),second.encode()).decode()}
        self.assertEqual(422,self.client.post(lookup).status_code)
        self.sync.ranges.fetch_key=lambda *args:{'chave':first,'nsu':9,'modelo':'65','xml':raw.decode()}
        result=self.client.post(lookup)
        self.assertEqual(200,result.status_code,result.text)
        while process(self.core.db):pass
        self.assertEqual(raw,get(first).content)
        self.assertEqual('available',self.client.post(lookup).json()['state'])
        bundle=self.client.get(url+'/svrs/originais',params={'period':'2026-01','keys':first})
        self.assertEqual(200,bundle.status_code,bundle.text[:100] if bundle.status_code!=200 else '')
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
            self.assertEqual(raw,archive.read(first+'.xml'))
        self.assertEqual(404,get(key(8)).status_code)
        self.assertEqual(0,self.cursor())
        self.assertEqual([],self.core.documents(self.cid))

    def test_list_link_without_nsu_reloads_after_restart_and_reaches_acervo(self):
        import re
        from app.nfstock_ranges import RangeJobs
        key = re.search(rb'Id="NFe([^"]+)"',self.raw)[1].decode()
        url = self.scope('/integrations/nfstock')
        job = self.client.post(url+'/ranges',json={'target':self.target,'mode':'dates',
            'start':'2024-11-30','end':'2026-12-01'}).json()
        counter = []
        downloads = []
        original = self.raw.replace(b'><',b'>\r\n<',1)
        def listing(crm,target,token,job):
            counter.append((job['position'],job['model']))
            items = [{'chave':key,'emissao':'2024-11-30','url_download':'https://bucket.example/nota?sig='+str(len(counter))}] if counter[-1]==('2024-11-30',0) else []
            return dict(total=len(items),pagina=1,paginas=len(items),documentos=items)
        def download(link,crm,target,token):
            downloads.append(link)
            return original
        self.sync.fetch_xml = download
        self.sync.ranges.fetch_page = listing
        self.sync.ranges.step(self.cid,self.target)
        self.sync.ranges = RangeJobs(self.sync)  # New worker, persisted key and no signed URLs.
        self.sync.ranges.fetch_page = listing
        self.sync.ranges.fetch_key = lambda *args:self.fail('A listing link already supplies the original')
        self.sync.ranges.step(self.cid,self.target)
        self.assertEqual(['https://bucket.example/nota?sig=2'],downloads)
        listing_response = self.client.get(url+'/originals')
        self.assertEqual(200,listing_response.status_code,listing_response.text)
        row = listing_response.json()['rows'][0]
        self.assertEqual('fila',row['state'])
        self.assertEqual(original,self.client.get(url+'/originals/'+row['protocol']+'.xml').content)
        self.assertTrue(process(self.core.db))
        row = self.client.get(url+'/originals?q='+key).json()['rows'][0]
        self.assertEqual(('concluido',key),(row['state'],row['doc']))
        self.assertEqual([],self.core.documents(self.cid))
        for _ in range(60):
            self.sync.ranges.step(self.cid,self.target)
        finished = self.client.get(url+'/ranges').json()[0]
        self.assertEqual(('completed',1,0),(finished['state'],finished['archive_count'],self.cursor()))
        with self.core.db.read() as conn:
            self.assertFalse(conn.execute("SELECT 1 FROM operations WHERE result_json LIKE '%bucket.example%'").fetchone())
        self.activate(self.b['id'])
        other = self.scope('/integrations/nfstock',self.b['id'])
        self.assertEqual([],self.client.get(other+'/originals').json()['rows'])
        self.assertEqual(404,self.client.get(other+'/originals/'+row['protocol']+'.xml').status_code)

    def test_link_for_incremental_and_rescan_reuses_original(self):
        import re
        key = re.search(rb'Id="NFe([^"]+)"',self.raw)[1].decode()
        data = self.page(1,1,1,9)
        data['documentos'] = [{'nsu':9,'chave':key,'modelo':'55','url_download':'https://bucket.example/nota'}]
        seen = []
        self.sync.fetch_xml = lambda link,crm,t,token:seen.append(t) or self.raw
        self.responses.extend([data,data])
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        self.client.post(self.scope('/integrations/nfstock/sync-all')).raise_for_status()
        self.assertEqual('completed',self.sync.collect(self.cid,self.uid,self.target)['state'])
        self.assertEqual([self.target,self.target],seen)
        self.assertEqual([(0,1,True),(0,1,True)],self.calls)
        self.assertEqual(1,len(self.client.get(self.scope('/integrations/nfstock/originals')).json()['rows']))
        # A mismatched or HTML response must never enter the inbox or advance the confirmed NSU.
        for invalid in (b'<html>login</html>',self.raw.replace(key.encode(),('1'*44).encode())):
            self.sync.fetch_xml = lambda *args:invalid
            self.responses.append(data | {'documentos':[data['documentos'][0]|{'nsu':10}]})
            failure = self.sync.collect(self.cid,self.uid,self.target)
            self.assertEqual(('failed','nfstock_invalid_xml',9),(failure['state'],failure['error'],self.cursor()))

    def test_full_sync_isolates_companies_and_enqueues_all_linked_establishments(self):
        other='12345678000276'
        # Register a second active branch of A and keep B as an unrelated company.
        with self.core.db.transaction() as conn:
            from app.core import now
            conn.execute("""INSERT INTO masters(company_id,kind,code,name,tax_id,data_json,active,created_at,updated_at)
                         VALUES(?,'establishment','002','Filial sintética',?,'{}',1,?,?)""",(self.cid,other,now(),now()))
        self.sync.save(self.cid,self.uid,{'crm':'52','targets':[self.target,other],'interval_minutes':0,'token':''})
        url=self.scope('/integrations/nfstock/sync-all')
        queued=self.client.post(url)
        self.assertEqual(202,queued.status_code,queued.text)
        self.assertCountEqual([self.target,other],queued.json()['targets'])
        self.assertCountEqual([(self.cid,self.uid,self.target),(self.cid,self.uid,other)],self.sync.due())
        calls=[]
        self.sync.fetch=lambda crm,t,token,cursor,page,xml=True:calls.append((t,cursor)) or self.page(1,1,1,5)
        for task in self.sync.due():
            self.sync.collect(*task)
        self.assertCountEqual([(self.target,0),(other,0)],calls)
        self.assertEqual([],self.sync.due())
        self.assertEqual(2,len(self.client.get(self.scope('/integrations/nfstock/originals')).json()['rows']))
        self.assertEqual(0,len(self.sync.public(self.b['id'],self.uid)['states']))

    def test_resume_inside_large_page_after_download_throttling(self):
        inline=self.raw.decode()
        page={'total':3,'paginas':1,'pagina':1,'documentos':[
            {'nsu':1,'modelo':'55','xml':inline},
            {'nsu':2,'modelo':'55','url_download':'https://storage.example/two'},
            {'nsu':3,'modelo':'55','xml':' ','url_download':'https://storage.example/three'}]}
        self.responses.extend([page,page])
        attempts=[]
        def download(link,*args):
            attempts.append(link)
            if len(attempts)==2:
                error=DomainError('Aguarde.',429,'nfstock_rate_limit')
                error.wait=90
                raise error
            return self.raw.replace(b'</nfeProc>',f"<!--{link[-3:]}--></nfeProc>".encode())
        self.sync.fetch_xml=download
        before=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('partial',2,2,0),(before['state'],before['queued'],before['new'],self.cursor()))
        self.clock+=91
        after=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('completed',3,3,3),(after['state'],after['queued'],after['new'],self.cursor()))
        self.assertEqual(['two','three','three'],[link.rsplit('/',1)[-1] for link in attempts])

    def test_oversized_page_falls_back_to_references_with_same_pagination(self):
        from app.nfstock import PAGE_SIZE
        calls=[]
        def listing(crm,target,token,cursor,page,xml=True,size=None):
            calls.append((page,xml,size))
            if xml:
                raise DomainError('Lote grande.',502,'nfstock_payload_size')
            return {'total':1,'paginas':1,'pagina':1,'documentos':[{'nsu':8,'modelo':'55'}]}
        self.sync.fetch=listing
        self.sync.ranges.fetch_nsu=lambda *args:{'nsu':8,'modelo':'55','xml':self.raw.decode()}
        result=self.sync.collect(self.cid,self.uid,self.target)
        self.assertEqual(('completed',1,8),(result['state'],result['new'],self.cursor()))
        self.assertEqual([(1,True,None),(1,False,PAGE_SIZE)],calls)

    def test_period_keeps_cancellation_xml_alongside_cte(self):
        import re
        from app.nfstock_ranges import MODELS
        raw=synthetic_xml('auditor_cte',self.target)
        key=re.search(rb'Id="CTe([^"]+)"',raw)[1].decode()
        event=('<procEventoCTe xmlns="http://www.portalfiscal.inf.br/cte"><eventoCTe><infEvento>'
               f'<chCTe>{key}</chCTe><tpEvento>110111</tpEvento></infEvento></eventoCTe></procEventoCTe>').encode()
        link='https://storage.example/'
        def listing(crm,t,token,job):
            items=[{'chave':key,'emissao':job['position'],'url_download':link+'note',
                    'evento_cancelamento':{'url_download':link+'event'}}] if MODELS[job['model']]=='cte' else []
            return dict(total=len(items),pagina=1,paginas=len(items),documentos=items)
        self.sync.ranges.fetch_page=listing
        self.sync.fetch_xml=lambda uri,*args:{link+'note':raw,link+'event':event}[uri]
        self.sync.ranges.start(self.cid,self.uid,self.target,dict(mode='dates',start='2026-01-01',end='2026-01-31'))
        for _ in range(6):
            self.sync.ranges.step(self.cid,self.target)
        finished=self.sync.public(self.cid,self.uid)['ranges'][0]
        self.assertEqual(('completed',2),(finished['state'],finished['archive_count']))
        with self.core.db.read() as conn:
            self.assertEqual({raw,event},{bytes(r[0]) for r in conn.execute("SELECT raw FROM intake_batches WHERE origin='NF-Stock'")})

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

    def test_worker_consumes_pending_historical_job(self):
        import asyncio
        from contextlib import suppress
        ranges = self.sync.ranges
        ranges.fetch_nsu = lambda crm,target,token,nsu: {'nsu':int(nsu),'modelo':'55','xml':self.raw.decode()}
        job = ranges.start(self.cid,self.uid,self.target,{'mode':'nsu','start':'17','end':'17'})
        self.assertEqual('queued',job['state'])

        async def wait_for_original():
            worker = asyncio.create_task(ranges.run())
            try:
                async with asyncio.timeout(6):
                    while True:
                        with self.core.db.read() as conn:
                            state = ranges.list(conn,self.cid)[0]
                        if state['state']=='completed':
                            return state
                        await asyncio.sleep(0.05)
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

        result = asyncio.run(wait_for_original())
        self.assertEqual(1,result['archive_count'])
        with self.core.db.read() as conn:
            original = conn.execute("SELECT raw FROM intake_batches WHERE company_id=? AND origin='NF-Stock'",(self.cid,)).fetchone()
        self.assertEqual(self.raw,bytes(original[0]))


class NFStockDownloadTests(unittest.TestCase):
    def test_compressed_and_base64_original_preserve_bytes(self):
        from base64 import encodebytes
        from gzip import compress
        from io import BytesIO
        from zipfile import ZipFile
        from app.nfstock import xml_content
        raw=b'<?xml version="1.0" encoding="iso-8859-1"?><CompNfse><Nome>Jo\xe3o</Nome></CompNfse>'
        archive=BytesIO()
        with ZipFile(archive,'w') as z:
            z.writestr('nota.xml',raw)
        for source in (raw,raw.decode('iso8859-1'),encodebytes(compress(raw)).decode(),archive.getvalue()):
            self.assertEqual(raw,xml_content({'modelo':'NFS-e','xml':source}))
        with self.assertRaises(DomainError):
            xml_content({'modelo':'NFS-e','xml':b'<html><body>Entrar</body></html>'})

    def test_redirect_authentication_and_unavailable_links(self):
        from unittest.mock import Mock, patch
        from app.nfstock_download import HOST, download_xml
        first=Mock(status=302)
        first.getheader.return_value='https://storage.example/nota?signature=fixture'
        second=Mock(status=200)
        second.read.return_value=b'<original/>'
        with (patch('app.nfstock_download.public_addresses',return_value=['192.0.2.1']) as resolve,
              patch('app.nfstock_download.HTTPSConnection') as conn,
              patch('app.nfstock_download.socket.create_connection'), patch('app.nfstock_download.ssl.create_default_context')):
            conn.return_value.getresponse.side_effect=[first,second]
            self.assertEqual(b'<original/>',download_xml(HOST+'/api/v1/000001/company/documentos/1','000001','company','fixture'))
            requests=conn.return_value.request.call_args_list
            self.assertEqual('Bearer fixture',requests[0].kwargs['headers']['Authorization'])
            self.assertNotIn('Authorization',requests[1].kwargs['headers'])
            self.assertEqual(['ms-exportacao-nfstock.pack.alterdata.com.br','storage.example'],[r.args[0] for r in resolve.call_args_list])
        with patch('app.nfstock_download.socket.create_connection') as connect:
            with self.assertRaises(DomainError) as failure:
                download_xml('https://127.0.0.1/nota','000001','company','fixture')
            self.assertEqual('nfstock_link',failure.exception.code)
            connect.assert_not_called()


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'), 'Requires disposable PostgreSQL 17')
class PostgresNFStockTests(PostgresFixture,NFStockTests):
    def test_worker_consumes_pending_historical_job(self):
        # Apply a language collation even when the CI cluster was initialized with locale C.
        with self.core.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM pg_collation WHERE collname='pt-BR-x-icu'").fetchone():
                conn.execute('ALTER TABLE meta ALTER COLUMN key TYPE TEXT COLLATE "pt-BR-x-icu"')
        super().test_worker_consumes_pending_historical_job()
