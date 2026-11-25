"""Aceite do registro de serviços em PostgreSQL real, com transporte exclusivamente simulado."""
import base64
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import test_reception_adn as adn
from test_postgres_operational import PostgresFixture, DSN
from test_reception_bookkeeping import xml
from test_reception_remote import MATRIX
from app.reception_transport import RemoteReply
from app.service_reprocess import reprocess


def note(number, incoming=False, retained=True):
    raw=xml(number,incoming,'2' if retained else '1').replace(b'2026-09-01',b'2026-11-01')
    if not retained: raw=raw.replace(b'98.00',b'100.00')
    return raw


def event(number, replacement=None):
    code='e105102' if replacement else 'e101101'
    ref=f'<chSubstituta>{replacement:050d}</chSubstituta>' if replacement else ''
    return (f'<evento xmlns="{adn.NFSE_NS}"><infEvento><nSeqEvento>1</nSeqEvento><dhProc>2026-11-16T10:00:00-03:00</dhProc>'
            f'<pedRegEvento><infPedReg><tpAmb>1</tpAmb><chNFSe>{number:050d}</chNFSe><{code}>{ref}</{code}>'
            '</infPedReg></pedRegEvento></infEvento></evento>').encode()


class Harness(unittest.TestCase):
    setUp=adn.AdnCaptureTests.setUp
    setUpBase=adn.AdnCaptureTests.setUpBase
    tearDown=adn.AdnCaptureTests.tearDown
    create_company=adn.AdnCaptureTests.create_company
    activate=adn.AdnCaptureTests.activate
    scope=adn.AdnCaptureTests.scope

    def post(self,path,body,status=200):
        r=self.client.post(self.scope(path),json=body)
        self.assertEqual(status,r.status_code,r.text)
        return r.json()

    def upload(self,raw,filename):
        return self.post('/imports/preview',{'period':'2026-11','filename':filename,
            'content_base64':base64.b64encode(raw).decode(),'options':{'posting_date':'2026-11-15'}})

    def configure(self,direction,model=True):
        accounts={r['access_code']:r['id'] for r in self.core.accounts(self.a['id'])}
        p=dict(scope='company',direction=direction,valid_from='2026-01-01',expected_version=0,
               base=True,iss=False,iss_withheld=True,source='Critério de teste')
        if model:
            debit,credit=('3','5') if direction=='outgoing' else ('6','4')
            m=self.post('/masters/accounting_model',dict(code='SERV-'+direction,name='Modelo de teste',data=dict(
                debit_account_id=accounts[debit],credit_account_id=accounts[credit],status='validated',direction=direction,
                history='Serviço de teste',source='Política sintética',responsible='Teste',valid_from='2026-01-01')),201)
            p.update(model_id=m['id'],retention_accounts={'iss_withheld':accounts['4' if direction=='outgoing' else '3']})
        return self.post('/service-books/profiles',p)

    def rows(self,month='2026-11'):
        r=self.client.get(self.scope('/service-books?period='+month))
        self.assertEqual(200,r.status_code,r.text)
        return r.json()['rows']

    def confirm(self,items,whole=False):
        data=dict(period='2026-11',posting_date='2026-11-15')
        refs={r['ref']:r['revision'] for r in items}
        if whole: data.update(filters={'direction':items[0]['direction']},reviewed=refs)
        else: data['selection']=refs
        return self.post('/service-books/confirm',data)['results']

    def integrate(self,ids,preview=None):
        body=dict(period='2026-11',documents=ids)
        p=preview or self.post('/service-books/accounting/preview',body)['results']
        return self.post('/service-books/accounting/confirm',dict(body,fingerprints={str(r['document_id']):r['fingerprint'] for r in p if r.get('fingerprint')}))['results']

    def report(self,kind):
        r=self.client.get(self.scope('/service-books/reports/'+kind+'?period=2026-11'))
        self.assertEqual(200,r.status_code,r.text)
        return r.json()


@unittest.skipUnless(DSN,'Requer PostgreSQL 17 de teste')
class ServiceRegisterTests(PostgresFixture,Harness):
    def test_directions_withholding_reports_and_balanced_accruals(self):
        def goods_books():
            books={}
            for kind in ('fiscal-entries','fiscal-outputs'):
                r=self.client.get(self.scope('/business-reports/'+kind+'?start=2026-11-01&end=2026-11-30'))
                self.assertEqual(200,r.status_code,r.text)
                data=r.json(); books[kind]=(data['rows'],data['totals'])
            return books
        old=goods_books()
        for direction in ('outgoing','incoming'): self.configure(direction)
        for n,op,ret in ((1,False,True),(2,False,False),(3,True,True),(4,True,False)):
            self.upload(note(n,op,ret),f'nota-{n}.xml')
        rows=self.rows()
        self.assertEqual(4,len(rows))
        self.assertTrue(all(r['booking']=='received' and not r['document_id'] for r in rows))
        for r in [r for r in rows if r['direction']=='outgoing']:
            self.assertEqual('booked',self.confirm([r])[0]['result'])
        booked=self.confirm([r for r in rows if r['direction']=='incoming'],whole=True)
        self.assertEqual(['booked','booked'],[r['result'] for r in booked],booked)
        ids=[r['document_id'] for r in self.rows()]
        plans=self.post('/service-books/accounting/preview',dict(period='2026-11',documents=ids))['results']
        self.assertEqual([(10000,10000)]*4,[(r.get('debit_cents'),r.get('credit_cents')) for r in plans],plans)
        self.assertTrue(all('sem comprovação' in r['financial_pending'] for r in plans))
        self.assertEqual([2,2,3,3],sorted(len(r['lines']) for r in plans))
        self.assertTrue(all(r['result']=='integrated' for r in self.integrate(ids,plans)))
        self.assertEqual(20000,self.report('provided')['totals']['total_cents'])
        self.assertEqual(20000,self.report('taken')['totals']['total_cents'])
        self.assertEqual(400,self.report('retentions')['totals']['iss_withheld_cents'])
        self.assertEqual(0,self.report('reconciliation')['totals']['diferenca_cents'])
        self.assertTrue(all('sem comprovação' in row['pendencia'] for row in self.report('pending')['rows']))
        self.assertEqual(old,goods_books())
        with self.core.db.read() as conn:
            self.assertEqual(0,conn.execute('SELECT count(*) FROM titles WHERE company_id=?',(self.a['id'],)).fetchone()[0])
        for fmt in ('csv','pdf','xlsx'):
            r=self.client.get(self.scope('/service-books/reports/provided?period=2026-11&format='+fmt))
            self.assertEqual(200,r.status_code,r.text[:100] if fmt=='csv' else fmt)
            self.assertTrue(r.content)

    def test_parallel_sources_booking_accounting_and_reprocessing(self):
        self.configure('outgoing')
        raw=note(7)
        self.transport.reply=RemoteReply(200,json.dumps(adn.page([adn.packet(1,xml=raw)|{'ChaveAcesso':f'{7:050d}'}],environment='PRODUCAO')).encode())
        def receive():
            return self.post('/imports/reception/query',dict(provider='nfse_adn',environment='production',period='2026-11',idempotency_key='parallel-service-adn'))
        def together(first,second):
            gate=Barrier(2)
            def gated(fn): gate.wait(timeout=15); return fn()
            with ThreadPoolExecutor(2) as pool:
                a,b=[pool.submit(gated,fn) for fn in (first,second)]
                return a.result(),b.result()
        together(receive,lambda:self.upload(raw,'origem-api.xml'))
        one,=self.rows()
        self.assertEqual({'api','adn'},{s['channel'] for s in one['sources']})
        for s in one['sources']:
            self.assertEqual(raw,self.client.get(self.scope('/service-books/sources/'+s['source_id']+'/xml')).content)
        together(lambda:self.confirm([one]),lambda:self.confirm([one]))
        booked,=self.rows(); did=booked['document_id']
        plans=self.post('/service-books/accounting/preview',dict(period='2026-11',documents=[did]))['results']
        together(lambda:self.integrate([did],plans),lambda:self.integrate([did],plans))
        self.assertEqual(1,len(self.core.documents(self.a['id'])))
        self.assertEqual(1,len(self.core.journals(self.a['id'])))
        for write in (False,True,True):
            audit=reprocess(self.core,self.a['id'],MATRIX,'2026-11',self.uid,write)
            self.assertEqual({'created':0,'linked':0,'review':0,'ignored':2},audit['totals'],audit)

    def test_event_before_invoice_substitution_and_traceable_reversal(self):
        self.configure('outgoing'); self.upload(event(11,12),'anterior.xml')
        self.assertEqual('unlinked_event',self.rows()[0]['situation'])
        self.upload(note(11),'original.xml'); self.upload(note(12),'substituta.xml')
        row=next(r for r in self.rows() if r['number']=='11')
        self.assertEqual('substituted',row['situation']);self.assertEqual(f'{12:050d}',row['events'][0]['replacement'])
        self.assertEqual('review',self.confirm([row])[0]['result'])
        substitute=next(r for r in self.rows() if r['number']=='12')
        did=self.confirm([substitute])[0]['document_id']
        jid=self.integrate([did])[0]['journal_id']
        self.upload(event(12),'cancelamento.xml')
        row=next(r for r in self.rows() if r['number']=='12')
        self.assertEqual(('cancelled','booked','integrated'),(row['situation'],row['booking'],row['accounting']))
        body=dict(document_id=did,date='2026-11-20',reason='Estorno conforme evento sintético',revision=row['revision'])
        correction=self.post('/service-books/correct',body)
        self.assertTrue(self.post('/service-books/correct',body)['duplicate'])
        self.assertEqual(jid,self.client.get(self.scope('/service-books/journals/'+str(correction['reversal_id']))).json()['reversal_of'])
        self.assertEqual(0,self.report('provided')['totals']['total_cents'])
        self.assertEqual(0,self.report('reconciliation')['totals']['diferenca_cents'])

    def test_correction_moves_only_in_next_open_period(self):
        self.configure('outgoing');self.upload(note(52),'original.xml')
        did=self.confirm(self.rows())[0]['document_id']; self.integrate([did])
        for module in ('fiscal','accounting'):
            self.post('/periods/close',dict(period='2026-11',module=module,reason='Encerramento de teste'))
        self.upload(event(52),'evento-recebido.xml')
        row,=self.rows();body=dict(document_id=did,revision=row['revision'],reason='Cancelamento apurado em dezembro')
        self.post('/service-books/correct',dict(body,date='2026-11-28'),409)
        self.post('/service-books/correct',dict(body,date='2026-12-02'))
        self.assertEqual(10000,self.report('provided')['totals']['total_cents'])
        r=self.client.get(self.scope('/service-books/reports/reconciliation?period=2026-12')).json()
        self.assertEqual((-10000,-10000,0),(r['totals']['total_cents'],r['totals']['contabil_cents'],r['totals']['diferenca_cents']))

    def test_versioned_profiles_permissions_and_non_mutating_script_default(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from app.service_reprocess import main
        from app.service_profiles import resolve
        from app.core import DomainError
        import sys
        cid=self.a['id']; self.upload(note(63),'validacao.xml')
        common=dict(valid_from='2025-01-01',base=False,iss=False,iss_withheld=True,expected_version=0,source='Teste de vigência')
        self.post('/service-books/profiles',dict(common,scope='global'))
        self.post('/service-books/profiles',dict(common,scope='company',base=True,valid_from='2026-01-01'))
        self.post('/service-books/profiles',dict(common,scope='company',target=MATRIX,direction='outgoing',iss=True))
        doc=dict(direction='outgoing',service_bookkeeping={'target':MATRIX},posting_date='2026-11-15')
        with self.core.db.read() as c:
            self.assertTrue(resolve(c,cid,doc)['iss'])
            self.assertTrue(resolve(c,cid,dict(doc,direction='incoming'))['base'])
            self.assertEqual('global',resolve(c,cid,dict(doc,direction='incoming',posting_date='2025-05-01'))['scope'])
        with patch.object(sys,'argv',['service_reprocess','--empresa',str(cid),'--estabelecimento',MATRIX,'--usuario',str(self.uid),'--competencia','2026-11']), redirect_stdout(StringIO()) as output:
            main()
        self.assertEqual('simulation',json.loads(output.getvalue())['mode'])
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE users SET role='operator' WHERE id=?",(self.uid,))
            conn.execute('INSERT INTO user_companies(user_id,company_id) VALUES(?,?) ON CONFLICT DO NOTHING',(self.uid,cid))
            conn.execute("INSERT INTO user_permissions VALUES(?,?,'fiscal.documents','book','deny')",(self.uid,cid))
        self.post('/service-books/confirm',dict(period='2026-11',posting_date='2026-11-15',selection={}),403)
        self.assertEqual([],self.core.documents(cid))

    def test_conflicting_xml_versions_and_establishment_classification(self):
        from test_reception_remote import BRANCH
        self.configure('outgoing')
        raw=note(73)
        self.upload(raw,'origem.xml');self.upload(raw.replace(b'100.00',b'110.00'), 'revisao.xml')
        row,=self.rows()
        self.assertEqual(2,len(row['versions']));self.assertEqual('review',self.confirm([row])[0]['result'])
        from hashlib import sha256
        self.post('/service-books/versions',dict(ref=row['ref'],period=row['period'],revision=row['revision'],sha256=sha256(raw).hexdigest(),reason='Conferência do original'))
        posted=self.confirm(self.rows())
        self.assertEqual('booked',posted[0]['result'],posted)
        self.post('/masters/establishment',dict(code='FILIAL',name='Filial de teste',tax_id=BRANCH,data={'state':'SP'}),201)
        self.upload(note(74),'entre-estabelecimentos.xml')
        ambiguous=next(r for r in self.rows() if r['number']=='74')
        self.assertEqual('review',ambiguous['direction'])
        self.post('/service-books/classify',dict(ref=ambiguous['ref'],period=ambiguous['period'],revision=ambiguous['revision'],target=MATRIX,reason='Serviço prestado pela matriz'))
        classified=next(r for r in self.rows() if r['number']=='74')
        self.assertEqual(('outgoing',MATRIX),(classified['direction'],classified['target']))
        self.assertEqual('booked',self.confirm([classified])[0]['result'])
        self.configure('incoming')
        self.post('/imports/preview',dict(period='2026-11',filename='xml-filial.xml',
            content_base64=base64.b64encode(note(74)).decode(),options={'posting_date':'2026-11-15','service_establishment':BRANCH}))
        incoming=next(r for r in self.rows() if r['number']=='74' and r['direction']=='incoming')
        self.assertEqual(BRANCH,incoming['target'])
        self.assertEqual('booked',self.confirm([incoming])[0]['result'])
        self.assertEqual(2,len({r['document_id'] for r in self.rows() if r['number']=='74'}))

    def test_national_totals_reach_assisted_without_book_or_tax_credit(self):
        from app.assisted_store import BETA
        raw=note(16).replace(b'</infNFSe>',b'<IBSCBS><totCIBS><gIBS><vIBSTot>0.10</vIBSTot></gIBS><gCBS><vCBS>0.90</vCBS></gCBS></totCIBS></IBSCBS></infNFSe>')
        self.upload(raw,'com-ibscbs.xml')
        r=self.client.get(self.scope('/assisted'),params={'env':BETA,'period':'2026-11','source':'all'})
        self.assertEqual(200,r.status_code,r.text)
        p=r.json();self.assertEqual(1,p['count'])
        self.assertEqual((90,10),(p['totals']['xml_issued'],p['totals']['ibs_issued']))
        self.assertIsNone(p['rows'][0]['credit'])
        self.assertEqual([],self.core.documents(self.a['id']))

    def test_absent_account_closed_period_and_intermediary_review(self):
        self.configure('outgoing',False); self.upload(note(20),'nota.xml')
        did=self.confirm(self.rows())[0]['document_id']
        p=self.post('/service-books/accounting/preview',dict(period='2026-11',documents=[did]))['results'][0]
        self.assertEqual('review',p['result']);self.assertIn('modelo',p['reason'])
        raw=note(21).replace(MATRIX.encode(),b'99888777000101').replace(b'</toma>',f'</toma><interm><CNPJ>{MATRIX}</CNPJ></interm>'.encode())
        self.upload(raw,'intermediada.xml')
        self.assertTrue(any(r['direction']=='review' and r['problem'] for r in self.rows()))
        self.post('/periods/close',dict(period='2026-11',module='fiscal',reason='Conferência de teste'))
        self.post('/service-books/confirm',dict(period='2026-11',posting_date='2026-11-15',selection={'invalid':'invalid'}),409)
        self.assertEqual([],self.core.journals(self.a['id']))


from test_reception_manual_cursor import ManualCursorTests as _Cursor
from test_reception_bookkeeping import NfeBatchTests as _Nfe
from unittest.mock import patch


@unittest.skipUnless(DSN,'Requer PostgreSQL 17 de teste')
class ServiceCursorTests(PostgresFixture,_Cursor):
    def test_two_establishments_in_the_same_company_have_independent_cursors(self):
        from test_reception_remote import BRANCH
        result=self.client.post(self.scope('/masters/establishment'),json=dict(code='FILIAL',name='Filial sintética',tax_id=BRANCH,data={'state':'SP'}))
        self.assertEqual(201,result.status_code,result.text)
        query=self.scope('/reception-settings')+'?target='+BRANCH
        branch=self.client.get(query).json()['cursors']['nfse_adn']['production']
        body=self.body('nfse_adn','production','27')|dict(target=BRANCH,expected_revision=branch['revision'])
        self.adjust(body)
        self.assertEqual('000000000000027',self.client.get(query).json()['cursors']['nfse_adn']['production']['cursor'])
        self.assertEqual('000000000000000',self.settings()['cursors']['nfse_adn']['production']['cursor'])
        self.assertEqual('000000000000000',self.client.get(query).json()['cursors']['nfse_adn']['restricted_production']['cursor'])

    def test_storage_failure_then_resume_same_cursor(self):
        from app.core import DomainError
        import app.reception_service as rs
        store=rs.store_file;writes=[]
        self.transport.reply=RemoteReply(200,json.dumps(adn.page([adn.packet(1),adn.packet(2)])).encode())
        def interrupt(*args,**kwargs):
            writes.append(store(*args,**kwargs))
            if len(writes)==3: raise DomainError('Interrupção sintética entre arquivos',503,'synthetic_failure')
            return writes[-1]
        def receive(key):
            return self.client.post(self.scope('/imports/reception/query'),json=dict(provider='nfse_adn',
                environment='restricted_production',period='2026-11',idempotency_key=key))
        with patch.object(rs,'store_file',side_effect=interrupt):
            self.assertEqual(503,receive('broken-synthetic-query').status_code)
        self.assertEqual(3,len(writes))
        self.assertEqual('000000000000000',self.settings()['cursors']['nfse_adn']['restricted_production']['cursor'])
        with self.core.db.read() as conn:
            self.assertEqual(0,conn.execute('SELECT count(*) FROM stored_files WHERE company_id=?',(self.a['id'],)).fetchone()[0])
        self.clock[0]+=4000
        result=receive('resumed-synthetic-query')
        self.assertEqual(200,result.status_code,result.text)
        self.assertEqual('000000000000002',result.json()['cursor_after'])


@unittest.skipUnless(DSN,'Requer PostgreSQL 17 de teste')
class ServiceGoodsTests(PostgresFixture,_Nfe):
    def test_goods_transport_and_consumer_use_original_import_pipeline(self):
        from test_document_preview import DocumentPreviewTests
        models=[]
        for name in ('auditor_demo','auditor_nfce','auditor_cte'):
            doc,raw,_=DocumentPreviewTests.imported(self,name)
            models.append(doc['model'])
        self.assertEqual(['55','65','57'],models)
        self.assertEqual([],self.client.get(self.scope('/service-books?period=2026-11')).json()['rows'])


@unittest.skipUnless(DSN,'Requer PostgreSQL 17 de teste')
class ServiceMigrationTests(PostgresFixture,Harness):
    def setUp(self):
        import app.postgres_operational as pg
        legacy=pg.migrations()[:1]
        with patch.object(pg,'migrations',return_value=legacy): super().setUp()

    def test_upgrade_preserves_existing_documents_vault_history_original_journal_and_repair(self):
        from cryptography.hazmat.primitives.serialization import BestAvailableEncryption
        from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates
        from test_reception_remote import make_certificate,PASSWORD
        from app.reception_vault import CompanyA1Vault
        from app.postgres_operational import OperationalDatabase,PostgresSettings
        from app.service_register import SOURCE
        import os,tempfile
        with tempfile.TemporaryDirectory() as keys, patch.dict(os.environ,{'ESCRITURA_RECEPTION_VAULT_DIR':keys}):
            vault=CompanyA1Vault(self.core.db);key,cert=make_certificate()
            raw=serialize_key_and_certificates(b'TESTE',key,cert,None,BestAvailableEncryption(PASSWORD))
            vault.save(self.a['id'],self.uid,'teste',raw,PASSWORD.decode(),{'version':0,'environments':{'nfse_adn':['production'],'nfe_distribution':['homologation']},'allow_adn_procuration':False})
            self.configure('outgoing'); original=note(31);self.upload(original,'historico.xml')
            did=self.confirm(self.rows())[0]['document_id']; jid=self.integrate([did])[0]['journal_id']
            cid=self.a['id']
            with self.core.db.transaction() as c:
                c.execute("UPDATE documents SET business_key='key:'||key WHERE id=?",(did,))
                c.execute('DELETE FROM operations WHERE company_id=? AND scope=?',(cid,SOURCE))
            def snapshot():
                with self.core.db.read() as c:
                    return {k:[tuple(row.values()) for row in c.execute(q)] for k,q in (
                        ('docs','SELECT id,key,journal_id,extra_json FROM documents ORDER BY id'),
                        ('files','SELECT id,sha256 FROM stored_files ORDER BY id'),('vault/history','SELECT scope,key,result_json FROM operations ORDER BY scope,key'),
                        ('audit','SELECT * FROM audit ORDER BY id'),('journal','SELECT * FROM journals ORDER BY id'))}
            before=snapshot()
            from pathlib import Path
            from app.postgres_transfer import capture,restore_new
            from app.postgres_operational import migrations
            legacy_zip=Path(self.tmp.name)/'antes.zip'
            with patch('app.postgres_transfer.migrations',return_value=migrations()[:1]):
                capture(self.core.db,legacy_zip)
            OperationalDatabase(PostgresSettings(DSN,schema=self.schema),self.tmp.name)
            self.assertEqual(before,snapshot())
            self.assertEqual('verified',restore_new(self.core.db,legacy_zip,verify_only=True)['status'])
            with self.core.db.read() as c:
                history = c.execute('SELECT version,name,checksum FROM _escritura_migrations ORDER BY version').fetchall()
                self.assertEqual(
                    [(migration.version, migration.name, migration.checksum) for migration in migrations()],
                    [tuple(row.values()) for row in history],
                )
                self.assertEqual('nfse:1:'+MATRIX+':outgoing:'+f'{31:050d}',c.execute('SELECT business_key FROM documents WHERE id=?',(did,)).fetchone()[0])
            self.assertEqual(MATRIX,vault.load(cid,MATRIX,'nfse_adn','production').tax_id)
            simulated=reprocess(self.core,cid,MATRIX,'2026-11',self.uid)
            self.assertEqual(before,snapshot());self.assertEqual(1,simulated['totals']['created'])
            self.assertEqual(simulated['totals'],reprocess(self.core,cid,MATRIX,'2026-11',self.uid,True)['totals'])
            self.assertEqual(1,reprocess(self.core,cid,MATRIX,'2026-11',self.uid,True)['totals']['ignored'])
            self.assertEqual(jid,self.rows()[0]['journal_id'])


del _Cursor, _Nfe

if __name__=='__main__':
    unittest.main()
