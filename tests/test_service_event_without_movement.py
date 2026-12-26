"""Registro de evento já recebido, antes da escrituração: nenhuma operação externa."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from hashlib import sha256
from io import StringIO
import csv

from test_service_register_postgres import Harness, note, event
from tests.test_postgres_operational import PostgresFixture


class ServiceNoMovementTests(Harness):
    def row(self,number):
        return next(r for r in self.rows() if r['number']==str(number))

    def request(self,row,**extra):
        return {'period':row['period'],'ref':row['ref'],'revision':row['revision'],
                'posting_date':row['posting_date'] or '2026-11-15','reason':'Conferência do evento sintético',**extra}

    def snapshot(self):
        with self.core.db.read(snapshot=True) as conn:
            result={t:[dict(r) for r in conn.execute('SELECT * FROM '+t+' WHERE company_id=? ORDER BY id',(self.a['id'],))]
                    for t in ('documents','document_sources','titles','journals','tax_assessments','audit')}
            result['operations']=[dict(r) for r in conn.execute('SELECT * FROM operations WHERE company_id=? ORDER BY scope,key',(self.a['id'],))]
            return result

    def register(self,row,**extra):
        return self.post('/service-books/event-without-movement',self.request(row,**extra))

    def test_cancelled_received_without_document_is_registered_once_without_profile_or_movement(self):
        raw,ev=note(81),event(81)
        self.upload(raw,'original.xml');self.upload(ev,'cancelamento.xml')
        row=self.row(81)
        self.assertTrue(row['can_register_without_movement'])
        self.assertIsNone(row['document_id'])
        self.assertEqual([],self.core.documents(self.a['id']))
        self.assertEqual('review',self.confirm([row])[0]['result'])
        payload=self.request(row)
        response=self.post('/service-books/event-without-movement',payload)
        self.assertTrue(response['no_movement'])
        self.assertFalse(response['transmitted'])
        self.assertEqual(sha256(raw).hexdigest(),response['sha256'])
        self.assertEqual(sha256(ev).hexdigest(),response['events'][0]['sha256'])
        before=self.snapshot()
        self.assertTrue(self.post('/service-books/event-without-movement',payload)['duplicate'])
        self.assertEqual(before,self.snapshot())
        registered=self.row(81)
        self.assertEqual(('cancelled','booked','not_applicable'),(registered['situation'],registered['booking'],registered['accounting']))
        self.assertFalse(registered['problem'])
        self.assertFalse(registered['can_register_without_movement'])
        self.assertEqual('100.00',registered['service']['declared']['gross'])
        self.assertEqual('0.00',registered['fiscal_values']['accounting'])
        self.assertEqual('0.00',registered['fiscal_values']['iss'])
        self.assertEqual('',registered['financial_pending'])
        did=registered['document_id']
        doc=self.core.documents(self.a['id'])[0]
        self.assertEqual(10000,doc['total_cents'])
        self.assertEqual('cancelled',doc['document_state'])
        self.assertEqual(response,doc['service_event_without_movement'])
        self.assertEqual(raw,self.client.get(self.scope('/service-books/sources/'+registered['source']+'/xml')).content)
        self.assertEqual(ev,self.client.get(self.scope('/service-books/sources/'+registered['events'][0]['source_id']+'/xml')).content)
        assisted=self.client.get(self.scope('/assisted/service-books?period=2026-11&env=beta-producao')).json()
        self.assertEqual(0,assisted['totals']['outgoing']['documents'])
        self.assertFalse(assisted['rows'][0]['in_totals'])
        provided=self.report('provided')
        self.assertEqual(0,provided['totals']['total_cents'])
        self.assertEqual('Evento sem movimento',provided['rows'][0]['movimento'])
        self.assertEqual(0,provided['rows'][0]['iss_withheld_cents'])
        self.assertEqual([],self.report('pending')['rows'])
        recon=self.report('reconciliation')['rows'][0]
        self.assertEqual(0,recon['referencia_cents'])
        self.assertIsNone(recon['contabil_cents'])
        self.assertIsNone(recon['diferenca_cents'])
        fiscal=self.client.get(self.scope('/business-reports/fiscal-documents?start=2026-11-01&end=2026-11-30&status=cancelled')).json()
        self.assertEqual(0,fiscal['totals']['total_cents'])
        self.assertEqual(10000,fiscal['rows'][0]['original_document_total_cents'])
        taxes=self.client.get(self.scope('/business-reports/fiscal-taxes?start=2026-11-01&end=2026-11-30')).json()
        self.assertEqual([],taxes['rows'])
        plan=self.post('/service-books/accounting/preview',{'period':'2026-11','documents':[did]})['results'][0]
        self.assertEqual('review',plan['result'])
        self.assertIn('sem movimento',plan['reason'])
        self.post('/service-books/correct',{'document_id':did,'date':'2026-11-20','reason':'Teste','revision':registered['revision']},409)
        self.post('/service-books/adjust',{'document_id':did,'period':'2026-11','version':registered['version'],'field':'base','value':'100.00','reason':'Teste'},400)
        self.post('/titles',{'kind':'receivable','description':'Teste','document_id':did,
            'issue_date':'2026-11-15','due_date':'2026-11-25','amount':'100.00'},400)
        r=self.post('/rules',{'name':'ISS sintético','tax':'ISS','rate':'2','valid_from':'2026-01-01',
            'status':'validated','source':'Sintético','responsible':'Teste','direction':'outgoing'},201)
        self.post('/assessments/preview',{'period':'2026-11','tax':'iss','source':'Teste','responsible':'Teste','entries':[
            {'document_id':did,'rule_id':r['id'],'base':'100.00','effect':'debit','reason':'Teste'}]},400)
        self.assertEqual([],self.core.journals(self.a['id']))
        self.assertEqual([],self.core.titles(self.a['id']))
        # Reimport of the same XML does not create a second record or discard the marker.
        again=self.upload(raw,'de-novo.xml')
        result=self.post('/imports/'+str(again['id'])+'/confirm',{'preview_hash':again['preview_hash']})
        self.assertEqual(1,len(self.core.documents(self.a['id'])))
        self.assertEqual(response,self.core.documents(self.a['id'])[0]['service_event_without_movement'])
        self.assertEqual([],self.core.titles(self.a['id']))

    def test_pending_existing_document_preserves_posting_date_and_original_values(self):
        raw=note(82,True)
        batch=self.upload(raw,'tomada.xml')
        self.post('/imports/'+str(batch['id'])+'/confirm',{'preview_hash':batch['preview_hash']})
        self.upload(event(82),'evento.xml')
        row=self.row(82);did=row['document_id']
        self.assertIsNotNone(did);self.assertEqual('pending',row['booking'])
        self.assertTrue(row['can_register_without_movement'])
        snapshot=self.snapshot()
        self.post('/service-books/event-without-movement',self.request(row,posting_date='2026-11-22'),409)
        self.post('/service-books/event-without-movement',self.request(row,revision='stale'),409)
        self.assertEqual(snapshot,self.snapshot())
        result=self.register(row)
        self.assertEqual(did,result['document_id'])
        self.assertEqual(1,len(self.core.documents(self.a['id'])))
        doc=self.core.documents(self.a['id'])[0]
        self.assertEqual((10000,'0.00','100.00'),(doc['total_cents'],doc['service_bookkeeping']['values']['accounting'],doc['service_bookkeeping']['declared']['gross']))
        self.assertEqual(0,self.report('taken')['totals']['total_cents'])
        self.post('/periods/close',{'period':'2026-11','module':'fiscal','reason':'Conferência sintética'})
        self.assertEqual([],self.core.titles(self.a['id']))

    def test_substitution_event_before_original_and_no_implicit_second_movement(self):
        self.upload(event(83,84),'antecipado.xml')
        self.assertEqual('unlinked_event',self.rows()[0]['situation'])
        self.assertFalse(self.rows()[0].get('can_register_without_movement',False))
        self.upload(note(83),'original.xml');self.upload(note(84),'substituta.xml')
        original=self.row(83);replacement=self.row(84)
        self.assertTrue(original['can_register_without_movement'])
        self.assertFalse(replacement['can_register_without_movement'])
        self.assertEqual(f'{84:050d}',self.register(original)['events'][0]['replacement'])
        self.configure('outgoing')
        self.assertEqual('booked',self.confirm([self.row(84)])[0]['result'])
        report=self.report('provided')
        self.assertEqual(10000,report['totals']['total_cents'])
        self.assertEqual({'Evento sem movimento','Escrituração'},{r['movimento'] for r in report['rows']})
        self.assertEqual([],self.core.journals(self.a['id']))

    def test_substitution_xml_can_be_evidence_without_invented_event_protocol(self):
        original=note(94)
        replacement=note(95).replace(b'</infDPS>',f'<subst><chSubstda>{94:050d}</chSubstda></subst></infDPS>'.encode())
        self.upload(original,'original.xml');self.upload(replacement,'substituta.xml')
        row=self.row(94)
        self.assertEqual('substituted',row['situation'])
        self.assertTrue(row['can_register_without_movement'])
        registered=self.register(row)
        self.assertEqual(sha256(replacement).hexdigest(),registered['events'][0]['sha256'])
        self.assertEqual(f'{95:050d}',registered['events'][0]['replacement'])
        self.assertIsNone(registered['events'][0]['code'])
        self.assertEqual(0,self.report('provided')['totals']['total_cents'])
        self.assertEqual(1,len(self.core.documents(self.a['id'])))

    def test_conflicting_versions_unknown_event_and_test_environment_never_auto_resolve(self):
        raw=note(85)
        self.upload(raw,'original.xml');self.upload(raw.replace(b'100.00',b'101.00'),'conflito.xml')
        self.upload(event(85),'evento.xml')
        row=self.row(85)
        self.assertFalse(row['can_register_without_movement'])
        self.post('/service-books/event-without-movement',self.request(row),409)
        self.post('/service-books/versions',{'ref':row['ref'],'revision':row['revision'],'period':row['period'],
            'sha256':sha256(raw).hexdigest(),'reason':'Versão sintética conferida'})
        self.assertTrue(self.row(85)['can_register_without_movement'])
        self.upload(note(86),'outro.xml');self.upload(event(86).replace(b'e101101',b'e999999'),'evento-desconhecido.xml')
        self.assertFalse(self.row(86)['can_register_without_movement'])
        self.upload(note(87).replace(b'<tpAmb>1</tpAmb>',b'<tpAmb>2</tpAmb>'),'teste.xml')
        self.upload(event(87).replace(b'<tpAmb>1</tpAmb>',b'<tpAmb>2</tpAmb>'),'teste-evento.xml')
        self.assertFalse(self.row(87)['can_register_without_movement'])
        self.assertEqual([],self.core.documents(self.a['id']))

    def test_context_permission_closed_period_and_concurrent_replay(self):
        self.upload(note(88),'original.xml');self.upload(event(88),'evento.xml')
        body=self.request(self.row(88))
        before=self.snapshot()
        self.activate(self.b['id'])
        response=self.client.post(self.scope('/service-books/event-without-movement',self.b['id']),json=body)
        self.assertEqual(404,response.status_code,response.text)
        self.activate(self.a['id'])
        self.assertEqual(403,self.client.post(self.scope('/service-books/event-without-movement'),json=body,headers={'X-CSRF-Token':''}).status_code)
        self.assertEqual(before,self.snapshot())
        self.post('/periods/close',{'period':'2026-11','module':'fiscal','reason':'Conferência sintética'})
        self.post('/service-books/event-without-movement',body,409)
        self.post('/periods/reopen',{'period':'2026-11','module':'fiscal','reason':'Teste'})
        gate=Barrier(2)
        def run():
            gate.wait(timeout=15)
            return self.post('/service-books/event-without-movement',body)
        with ThreadPoolExecutor(2) as pool:
            results=[pool.submit(run) for _ in range(2)]
            results=[r.result() for r in results]
        self.assertEqual(1,sum(bool(r.get('duplicate')) for r in results))
        self.assertEqual(1,len(self.core.documents(self.a['id'])))

    def test_permission_to_register_source_only_when_import_and_creation_allowed(self):
        from fastapi.testclient import TestClient
        self.upload(note(90),'novo.xml');self.upload(event(90),'evento.xml')
        body=self.request(self.row(90))
        user=self.client.post('/api/users',json={'username':'conferente','password':'Senha-sintetica-123!',
            'role':'custom','company_ids':[self.a['id']], 'permissions':[
            {'company_id':self.a['id'],'routine':'fiscal.documents','action':action,'effect':'allow'}
            for action in ('read','edit','book')]})
        self.assertIn(user.status_code,(200,201),user.text)
        other=TestClient(self.app);self.addCleanup(other.close)
        login=other.post('/api/login',json={'username':'conferente','password':'Senha-sintetica-123!'})
        self.assertEqual(200,login.status_code,login.text);other.headers['X-CSRF-Token']=login.json()['csrf_token']
        self.activate(self.a['id'],client=other)
        before=self.snapshot()
        response=other.post(self.scope('/service-books/event-without-movement'),json=body)
        self.assertEqual(403,response.status_code,response.text)
        self.assertEqual(before,self.snapshot())

    def test_reconciliation_leaves_absent_posting_unknown_and_excludes_it_from_difference(self):
        self.configure('outgoing')
        self.upload(note(91),'pendente-contabil.xml')
        self.confirm(self.rows())
        report=self.report('reconciliation')
        row=report['rows'][0]
        self.assertEqual(10000,row['referencia_cents'])
        self.assertIsNone(row['contabil_cents'])
        self.assertIsNone(row['diferenca_cents'])
        self.assertNotIn('diferenca_cents',report['totals'])
        exported=self.client.get(self.scope('/service-books/reports/reconciliation?period=2026-11&format=csv'))
        self.assertEqual(200,exported.status_code)
        csv_row,=csv.DictReader(StringIO(exported.content.decode('utf-8-sig')),delimiter=';')
        self.assertEqual('',csv_row['Diferença'])
        for fmt in ('pdf','xlsx'):
            res=self.client.get(self.scope('/service-books/reports/reconciliation?period=2026-11&format='+fmt))
            self.assertEqual(200,res.status_code,res.text[:100] if res.status_code!=200 else fmt)

    def test_new_event_after_confirmation_is_visible_without_movement_or_duplicate(self):
        self.upload(note(89),'original.xml');self.upload(event(89),'cancelamento.xml')
        marker=self.register(self.row(89))
        from app.service_register import capture_source
        with self.core.db.transaction() as conn:
            capture_source(self.core.db,conn,self.a['id'],event(89),'mesmo-evento.xml','2026-11','teste','adn','mesma-origem')
        self.assertFalse(self.row(89)['problem'])
        self.upload(event(89).replace(b'<nSeqEvento>1</nSeqEvento>',b'<nSeqEvento>2</nSeqEvento>'),'novo-evento.xml')
        row=self.row(89)
        self.assertTrue(row['problem'])
        self.assertIn('Novo evento',row['problem'])
        self.assertEqual(marker,row['event_without_movement'])
        self.assertEqual(0,self.report('provided')['totals']['total_cents'])
        self.assertEqual(1,len(self.report('pending')['rows']))
        self.assertEqual([],self.core.journals(self.a['id']))


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'),'Exige PostgreSQL de testes.')
class PostgresServiceNoMovementTests(PostgresFixture,ServiceNoMovementTests):
    pass
