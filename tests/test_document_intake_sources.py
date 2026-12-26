"""Native source filters over stored originals, including the legacy direct ERP API."""
import re
import unittest
from pathlib import Path
from app import intake
from app.assisted_store import BETA
from tests import test_core as fixtures
from tests.test_postgres_operational import PostgresFixture


class SourceCases:
    def test_origins_are_independent_and_legacy_erp_remains_discoverable(self):
        self.a=self.create_company('ORIGENS','123456780001')
        self.activate(self.a['id'])
        cid=self.a['id']
        api=f'/integrations/v1/companies/{cid}'
        erp=self.client.post(self.scope('/integrations/credentials'),json={'scopes':['assisted:ingest']}).json()
        monitor=self.client.post(self.scope('/integrations/monitor'),json={'name':'Estação de teste'}).json()
        eh={'Authorization':'Bearer '+erp['token']}
        mh={'Authorization':'Bearer '+monitor['token']}
        root=(Path(__file__).parent/'fixtures/nfe_ficticia.xml').read_bytes().replace(b'<tpAmb>2',b'<tpAmb>1')
        old=re.search(rb'Id="NFe([0-9]{44})"',root)[1]
        def sample(n):
            base=old[:-10]+f'{n:09d}'.encode()
            rem=sum((x-48)*(i%8+2) for i,x in enumerate(reversed(base)))%11
            key=base+str(11-rem if rem>1 else 0).encode()
            return key.decode(), root.replace(old,key)
        shared,erponly,agentonly,legacy,testonly,nfstock=(sample(i) for i in range(1,7))
        def upload_erp(pair, label='ERP'):
            response=self.client.post(api+'/batches',headers=eh,params={'establishment':self.a['tax_id'],'filename':'erp.xml','origin':label},content=pair[1])
            self.assertEqual(202,response.status_code,response.text)
            return response.json()['protocol']
        def upload_agent(pair):
            response=self.client.post('/integrations/v1/monitor/files',headers=mh,params={'filename':'monitor.xml'},content=pair[1])
            self.assertEqual(202,response.status_code,response.text)
            return response.json()['protocol']
        ep=[upload_erp(shared),upload_erp(erponly),upload_erp((testonly[0],testonly[1].replace(b'<tpAmb>1',b'<tpAmb>2')))]
        mp=[upload_agent(shared),upload_agent(agentonly)]
        response=self.client.post(api+'/assisted/xml',headers=eh,params={'env':BETA},content=legacy[1])
        self.assertEqual(200,response.status_code,response.text)
        with self.core.db.transaction() as conn:
            n=intake.queue_original(conn,cid,'nfstock:test',self.a['tax_id'],'documental','NF-Stock','nfstock.xml',nfstock[1])['protocol']
        while intake.process(self.core.db):pass
        path=self.scope('/fiscal-sources')
        def keys(source):
            r=self.client.get(path,params={'period':'2026-11','source':source})
            self.assertEqual(200,r.status_code,r.text)
            return {x['doc'] for x in r.json()['rows']}
        self.assertEqual({shared[0],erponly[0],legacy[0]},keys('erp'))
        self.assertEqual({shared[0],agentonly[0]},keys('agent'))
        self.assertEqual({shared[0],erponly[0],agentonly[0],legacy[0]},keys('monitor'))
        self.assertEqual({nfstock[0]},keys('nfstock'))
        self.assertEqual({shared[0],erponly[0],agentonly[0],legacy[0],nfstock[0]},keys('all'))
        inbox=self.scope('/assisted/inbox')
        for origin, expected in [('ERP',ep),('Agente',mp),('NF-Stock',[n]),('all',ep+mp+[n])]:
            r=self.client.get(inbox,params={'env':'documental','origin':origin})
            self.assertEqual(200,r.status_code,r.text)
            self.assertEqual(set(expected),{b['protocol'] for b in r.json()})
        self.assertEqual(422,self.client.get(inbox,params={'env':'documental','origin':'desconhecida'}).status_code)
        r=self.client.post(path+'/preview',json={'period':'2026-11','source':'erp','keys':[agentonly[0]]})
        self.assertEqual(409,r.status_code,r.text)
        r=self.client.post(path+'/preview',json={'period':'2026-11','source':'erp','keys':[legacy[0]]})
        self.assertEqual(200,r.status_code,r.text)
        self.assertEqual([],self.core.documents(cid,'2026-11'))
        self.activate(self.b['id'])
        self.assertEqual(set(),{x['doc'] for x in self.client.get(self.scope('/fiscal-sources',self.b['id']),params={'period':'2026-11','source':'erp'}).json()['rows']})
        self.assertEqual([],self.client.get(self.scope('/assisted/inbox',self.b['id']),params={'env':'documental','origin':'ERP'}).json())


class SQLiteSources(SourceCases,unittest.TestCase):
    setUp,tearDown=fixtures.CoreApiTests.setUp,fixtures.CoreApiTests.tearDown
    create_company,activate,scope=fixtures.CoreApiTests.create_company,fixtures.CoreApiTests.activate,fixtures.CoreApiTests.scope


import os
@unittest.skipUnless(os.getenv('ESCRITURA_POSTGRES_TEST_DSN'),'Requires disposable PostgreSQL')
class PostgresSources(PostgresFixture,SQLiteSources):
    pass
