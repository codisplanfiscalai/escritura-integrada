"""ERP uploads to Escritura, independent of Receita/CGIBS endpoints."""
import hashlib
import io
import json
from pathlib import Path
import unittest
import zipfile

import test_integration_intake as existing
import test_postgres_operational as pg
from app import intake
from app.assisted_store import BETA,PILOT
from app.intake_txt import FIELDS
from tests import test_core as fixtures


class DocumentalCases:
    def erp(self):
        self.a=self.create_company('ERP_DOCUMENTAL','123456780001')
        self.activate(self.a['id'])
        issue=self.client.post(self.scope('/integrations/credentials'),json={'scopes':['assisted:ingest']})
        self.assertEqual(201,issue.status_code,issue.text)
        return f"/integrations/v1/companies/{self.a['id']}/batches",{'Authorization':'Bearer '+issue.json()['token']}

    def upload(self,path,h,raw,name='lote.zip',**params):
        return self.client.post(path,headers=h,params={'establishment':self.a['tax_id'],'filename':name}|params,content=raw)

    def fixture(self):
        return (Path(__file__).parent/'fixtures/nfe_ficticia.xml').read_bytes()

    def prepare(self,key,positions):
        return self.client.post(self.scope(f'/assisted/inbox/{key}/preview'),
                                json={'positions':positions,'period':'2026-11'})

    def test_documental_default_mixed_xml_sped_txt_and_independent_receipts(self):
        path,h=self.erp()
        binding=self.client.get(path+'/binding',headers=h).json()
        self.assertEqual('documental',binding['default_batch_mode'])
        self.assertEqual(['documental',BETA,PILOT],binding['supported_batch_modes'])
        spec={'signature':'VENDAS','version':'1','delimiter':';','columns':{k:k for k in FIELDS}}
        self.assertEqual(200,self.client.post(self.scope('/assisted/parameters/layouts'),json=spec).status_code)
        real=self.fixture().replace(b'<tpAmb>2',b'<tpAmb>1')
        test=self.fixture()
        sped=(Path(__file__).parent/'fixtures/sped_ficticio_020.txt').read_bytes()
        txt=(f"ESCRITURA|VENDAS|1|{self.a['tax_id']}\n"+';'.join(FIELDS)
             +'\noutgoing;55;187;001;2026-11-03;Cliente;12345678000195;5102;100.00\n').encode()
        z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as archive:
            for name,raw in [('real.xml',real),('teste.xml',test),('livro.sped',sped),('dados.txt',txt),('invalido.xml',b'<broken')]:
                archive.writestr(name,raw)
        raw=z.getvalue()
        response=self.upload(path,h,raw)
        self.assertEqual(202,response.status_code,response.text)
        received=response.json()
        key=received['protocol']
        self.assertEqual('documental',received['env'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),received['sha256'])
        self.assertEqual(key,self.upload(path,h,raw,'mesmos-bytes.zip',env='documental').json()['protocol'])
        waiting=self.client.get(path+'/'+key,headers=h).json()
        self.assertEqual('fila',waiting['state'])
        self.assertEqual([],waiting['files'])
        self.assertTrue(intake.process(self.core.db))
        result=self.client.get(path+'/'+key,headers=h).json()
        self.assertEqual('parcial',result['state'])
        files={f['filename']:f for f in result['files']}
        self.assertEqual(BETA,files['real.xml']['document_environment'])
        self.assertEqual(PILOT,files['teste.xml']['document_environment'])
        self.assertTrue(files['real.xml']['preparation_allowed'])
        self.assertFalse(files['teste.xml']['preparation_allowed'])
        for name in ('livro.sped','dados.txt'):
            self.assertIsNone(files[name]['document_environment'])
            self.assertTrue(files[name]['preparation_allowed'],files[name])
        self.assertFalse(files['invalido.xml']['preparation_allowed'])
        self.assertEqual([],self.core.documents(self.a['id'],'2026-11'))
        # Literal environment from processed XML, not an arbitrary calculated row.
        rh=files['real.xml']['sha']
        with self.core.db.transaction() as conn:
            for env,val in [(BETA,101),(PILOT,202)]:
                conn.execute("INSERT INTO intake_evaluations(company_id,env,sha,created,result) VALUES(?,?,?,?,?) ON CONFLICT(company_id,env,sha) DO UPDATE SET result=excluded.result",
                    (self.a['id'],env,rh,'2026-11-01',json.dumps([{'amount':val}])))
        again=self.client.get(path+'/'+key,headers=h).json()
        self.assertEqual([{'amount':101}],next(f for f in again['files'] if f['filename']=='real.xml')['calculated'])
        self.assertEqual(409,self.prepare(key,[files['teste.xml']['position']]).status_code)
        for name in ('real.xml','livro.sped','dados.txt'):
            prepared=self.prepare(key,[files[name]['position']])
            self.assertEqual(200,prepared.status_code,prepared.text)
            self.assertTrue(prepared.json()['can_confirm'],prepared.text)
        original=self.client.get(self.scope(f'/assisted/inbox/{key}/original'))
        self.assertEqual(raw,original.content)
        self.assertEqual(hashlib.sha256(original.content).hexdigest(),received['sha256'])
        listing=self.client.get(self.scope('/assisted/inbox'),params={'env':'documental'}).json()
        self.assertEqual([key],[r['protocol'] for r in listing])
        self.assertEqual('documental',listing[0]['env'])
        # Explicit legacy mode remains supported, separate idempotency scope.
        legacy=self.upload(path,h,real,'legado.xml',env=BETA)
        self.assertEqual(202,legacy.status_code,legacy.text)
        self.assertNotEqual(key,legacy.json()['protocol'])
        self.assertTrue(intake.process(self.core.db))
        self.assertEqual([key],[r['protocol'] for r in self.client.get(self.scope('/assisted/inbox'),params={'env':'documental'}).json()])
        self.assertEqual({key,legacy.json()['protocol']},{r['protocol'] for r in self.client.get(self.scope('/assisted/inbox'),params={'env':BETA}).json()})
        self.assertEqual([],self.core.documents(self.b['id'],'2026-11'))

    def test_wrong_credential_and_changed_establishment_cannot_read_old_receipt(self):
        path,h=self.erp()
        raw=self.fixture().replace(b'<tpAmb>2',b'<tpAmb>1')
        response=self.upload(path,h,raw,'real.xml')
        self.assertEqual(202,response.status_code,response.text)
        key=response.json()['protocol']
        second=self.client.post(self.scope('/integrations/credentials'),json={'scopes':['assisted:ingest']}).json()['token']
        self.assertEqual(404,self.client.get(path+'/'+key,headers={'Authorization':'Bearer '+second}).status_code)
        self.assertEqual(401,self.client.get(path.replace(str(self.a['id'])+'/batches',str(self.b['id'])+'/batches')+'/'+key,headers=h).status_code)
        new='123456780003'+fixtures.cnpj_digits('123456780003')
        with self.core.db.transaction() as conn:
            conn.execute('UPDATE companies SET tax_id=? WHERE id=?',(new,self.a['id']))
        self.assertEqual(404,self.client.get(path+'/'+key,headers=h).status_code)
        self.assertEqual(403,self.upload(path,h,raw,'real.xml').status_code)
        self.assertEqual(new,self.client.get(path+'/binding',headers=h).json()['establishment'])
        self.assertEqual(403,self.upload(path,h,raw,'real.xml',establishment=self.b['tax_id']).status_code)

    def test_concurrent_replay_same_bytes_one_original_and_worker_result(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        path,h=self.erp()
        raw=self.fixture().replace(b'<tpAmb>2',b'<tpAmb>1')
        barrier=Barrier(4)
        def send(n):
            barrier.wait(timeout=5)
            return self.upload(path,h,raw,f'tentativa-{n}.xml')
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(send,range(4)))
        self.assertTrue(all(r.status_code==202 for r in results),[r.text for r in results])
        keys={r.json()['protocol'] for r in results}
        self.assertEqual(1,len(keys))
        key=keys.pop()
        self.assertTrue(intake.process(self.core.db))
        self.assertFalse(intake.process(self.core.db))
        receipt=self.client.get(path+'/'+key,headers=h).json()
        self.assertEqual('disponivel',receipt['files'][0]['state'])
        self.assertEqual(1,len(receipt['files']))
        with self.core.db.read() as conn:
            self.assertEqual(1,conn.execute("SELECT count(*) FROM intake_batches WHERE company_id=?",(self.a['id'],)).fetchone()[0])
            self.assertEqual(raw,bytes(conn.execute("SELECT raw FROM intake_batches WHERE protocol=?",(key,)).fetchone()[0]))
        self.assertEqual([],self.core.documents(self.a['id'],'2026-11'))

    def test_invalid_mode_and_corrupted_original_cannot_prepare(self):
        path,h=self.erp()
        raw=self.fixture().replace(b'<tpAmb>2',b'<tpAmb>1')
        self.assertGreaterEqual(self.upload(path,h,raw,'real.xml',env='inventado').status_code,400)
        response=self.upload(path,h,raw,'real.xml')
        self.assertEqual(202,response.status_code,response.text)
        key=response.json()['protocol']
        self.assertTrue(intake.process(self.core.db))
        with self.core.db.transaction() as conn:
            conn.execute('UPDATE intake_files SET raw=? WHERE protocol=?',(b'<corrupt>',key))
        original=self.client.get(self.scope(f'/assisted/inbox/{key}/original?position=1'))
        self.assertEqual(409,original.status_code)
        p=self.prepare(key,[1])
        self.assertEqual(409,p.status_code,p.text)
        self.assertEqual('file_integrity',p.json()['code'])
        self.assertEqual([],self.core.documents(self.a['id'],'2026-11'))


class DocumentalTests(DocumentalCases,existing.IntakeTests):
    pass


@unittest.skipUnless(pg.DSN,'Requires disposable PostgreSQL 17')
class PostgresDocumentalTests(pg.PostgresFixture,DocumentalTests):
    pass
