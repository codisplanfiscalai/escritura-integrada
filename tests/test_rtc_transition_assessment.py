"""Competência 2027: memória de teste não é saldo fiscal exigível."""
import base64
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_fiscal_expansion as base
import test_sped_generator as sped
from tests.test_postgres_operational import PostgresFixture


class RTCTransitionTests(unittest.TestCase):
    setUp=base.FiscalExpansionTests.setUp
    tearDown=base.FiscalExpansionTests.tearDown
    create_company=base.FiscalExpansionTests.create_company
    activate=base.FiscalExpansionTests.activate
    scope=base.FiscalExpansionTests.scope
    document=base.FiscalExpansionTests.document
    post=base.FiscalExpansionTests.post
    journal=base.FiscalExpansionTests.journal
    reviewed=base.FiscalExpansionTests.reviewed
    booking=base.FiscalExpansionTests.booking
    rule=base.FiscalExpansionTests.rule
    memory=base.FiscalExpansionTests.memory
    finalize=base.FiscalExpansionTests.finalize
    own_xml=sped.SpedGeneratorApiTests.own_xml

    def start(self, competence):
        if not getattr(self, 'exercise_created', False):
            self.core.create_exercise(self.a['id'],{'module':'fiscal','year':2027,'reason':'Exercício sintético'},'teste')
            self.exercise_created=True
        self.activate(self.a['id'],competence)

    def snapshot(self):
        with self.core.db.read(snapshot=True) as conn:
            return {t:[dict(r) for r in conn.execute('SELECT * FROM '+t+' ORDER BY id')] for t in
                    ('documents','titles','journals','tax_assessments','tax_ledgers','tax_adjustments')}

    def imported_booked(self, comp, outgoing=True, number=420, reduced=False, rtc=True):
        from decimal import Decimal
        self.start(comp)
        if outgoing:
            xml=self.own_xml(number, '55').decode()
        else:
            xml=(Path(__file__).parent/'fixtures/nfe_ficticia.xml').read_text().replace('12345678000195',self.a['tax_id'])
        xml=xml.replace('2026-11-05',comp+'-05').replace('2026-12-05',comp+'-25').replace('352611','35'+comp[2:4]+comp[5:7])
        # Totals and rates are illustrative, not a fiscal classification.
        amount='1200.00' if reduced else '1000.00'
        cb,ib,pis,cof=('4.16','0.04','1.65','7.60') if reduced else ('10.40','0.10','0.65','3.00')
        def tax(rate):
            return format(Decimal(amount)*Decimal(rate)/100,'.2f')
        group=f'<PIS><PISAliq><CST>01</CST><vBC>{amount}</vBC><pPIS>{pis}</pPIS><vPIS>{tax(pis)}</vPIS></PISAliq></PIS><COFINS><COFINSAliq><CST>01</CST><vBC>{amount}</vBC><pCOFINS>{cof}</pCOFINS><vCOFINS>{tax(cof)}</vCOFINS></COFINSAliq></COFINS>'
        if rtc:
            group+=f'<IBSCBS><CST>000</CST><cClassTrib>000001</cClassTrib><gIBSCBS><vBC>{amount}</vBC><gIBSUF><pIBSUF>{ib}</pIBSUF><vIBSUF>{tax(ib)}</vIBSUF></gIBSUF><gIBSMun><pIBSMun>0.00</pIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun><vIBS>{tax(ib)}</vIBS><gCBS><pCBS>{cb}</pCBS><vCBS>{tax(cb)}</vCBS></gCBS></gIBSCBS></IBSCBS>'
        xml=xml.replace('100.00',amount).replace('50.00',format(Decimal(amount)/2,'.2f')).replace('</imposto>',group+'</imposto>')
        content=xml.encode()
        batch=self.post('/imports/preview',{'filename':f'teste-{comp}.xml','period':comp,'content_base64':base64.b64encode(content).decode()})
        self.post(f"/imports/{batch['id']}/confirm",{'preview_hash':batch['preview_hash']})
        docs=self.core.documents(self.a['id'],comp)
        self.assertEqual(1,len(docs))
        doc=docs[0]
        self.assertEqual('outgoing' if outgoing else 'incoming',doc['direction'])
        self.assertEqual(content,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)
        if not outgoing:
            # CFOP de entrada é uma decisão explícita do escritório.
            edit=self.client.put(self.scope(f"/documents/{doc['id']}"),json=doc|{'cfop':'1102',
                'items':[item|{'cfop':'1102'} for item in doc['items']], 'reason':'CFOP de entrada sintético conferido'})
            self.assertEqual(200,edit.status_code,edit.text)
            doc=edit.json()
            self.assertEqual('5102',doc['items'][0]['source_cfop'])
        book=self.post(f"/documents/{doc['id']}/review",{'version':doc['version'],'reason':'Conferência sintética'})
        book=self.post(f"/documents/{doc['id']}/book",self.booking(book,key='book-'+comp,generate_titles=False,lines=[]))['document']
        return book,batch,content

    def calculation(self,doc,tax,rate,base_value,effect):
        rule=self.rule(tax=tax.upper(),name='Teste '+tax+doc['period'],rate=rate,
                       valid_from=doc['period']+'-01',direction=doc['direction'])
        payload=self.memory(period=doc['period'],tax=tax,idempotency_key='memory-'+tax+doc['period'],
                            entries=[{'document_id':doc['id'],'rule_id':rule['id'],'base':base_value,'effect':effect,'reason':'Base sintética revisada'}])
        before=self.snapshot()
        preview=self.post('/assessments/preview',payload)
        self.assertEqual(before,self.snapshot())
        confirmed=payload|{'preview_fingerprint':preview['fingerprint'],'coverage_fingerprint':preview['coverage']['fingerprint']}
        saved=self.post('/assessments',confirmed)
        self.assertEqual(preview['snapshot'],saved['snapshot'])
        self.assertEqual(saved['id'],self.post('/assessments',confirmed)['id'])
        return saved

    def denied_final(self, saved):
        pre=self.snapshot()
        r=self.post(f"/assessments/{saved['id']}/finalize",{'period':saved['snapshot']['period'],
            'reason':'Revisão sintética','coverage_reviewed':True,'idempotency_key':'fin-'+str(saved['id'])},409)
        self.assertEqual('rtc_simulation_only',r['code'])
        self.assertEqual(pre,self.snapshot())

    def test_january_actual_rates_source_and_prior_tax_debits_separate(self):
        doc,batch,xml=self.imported_booked('2027-01')
        for name,rate,value in [('cbs','10.40',10400),('ibs','0.10',100),('pis','0.65',650),('cofins','3.00',3000)]:
            saved=self.calculation(doc,name,rate,'1000.00','debit')
            result=saved['snapshot']
            self.assertEqual(value,result['debit_cents'])
            if name in {'cbs','ibs'}:
                self.assertEqual(0,result['payable_cents'])
                self.assertEqual(value,result['rtc_transition']['simulated_payable_cents'])
                self.assertEqual(0,result['carry_credit_cents'])
                self.assertEqual({'cbs':'10.40','ibs':'0.10'},result['rtc_transition']['standard_document_test_rates_percent'])
                self.assertFalse(result['rtc_transition']['automatic_classification'])
                self.assertFalse(result['rtc_transition']['simples_non_regular_highlight_required'])
                self.denied_final(saved)
            else:
                self.assertEqual(value,result['payable_cents'])
                self.assertNotIn('rtc_transition',result)
                self.finalize(saved,'final-'+name)
        self.assertEqual(doc,self.core.documents(self.a['id'],'2027-01')[0])
        self.assertEqual(xml,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)
        counts=self.snapshot()
        self.assertEqual([],counts['titles'])
        self.assertEqual([],counts['journals'])
        self.assertEqual({'pis','cofins'},{r['tax'] for r in counts['tax_ledgers']})

    def test_february_reduced_test_credit_does_not_transport_to_march(self):
        doc,batch,xml=self.imported_booked('2027-02',outgoing=False,reduced=True)
        # Import/book never creates an apuração or grants a credit from the XML.
        self.assertEqual([],self.snapshot()['tax_assessments'])
        for name,rate,value in [('cbs','4.16',4992),('ibs','0.04',48),('pis','1.65',1980),('cofins','7.60',9120)]:
            saved=self.calculation(doc,name,rate,'1200.00','credit')
            result=saved['snapshot']
            self.assertEqual(value,result['credit_cents'])
            if name in {'cbs','ibs'}:
                self.assertEqual(value,result['rtc_transition']['simulated_carry_credit_cents'])
                self.assertEqual((0,0),(result['payable_cents'],result['carry_credit_cents']))
                self.denied_final(saved)
            else:
                self.assertEqual(value,result['carry_credit_cents'])
                self.finalize(saved,'final-'+name)
        self.assertEqual(xml,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)
        self.start('2027-03')
        for tax in ('cbs','ibs'):
            previous=self.client.get(self.scope(f'/tax-ledgers/previous?period=2027-03&tax={tax}')).json()
            self.assertEqual((None,0),(previous['ledger_id'],previous['carry_credit_cents']))
            future=self.post('/assessments/preview',self.memory(period='2027-03',tax=tax))
            self.assertEqual(0,future['snapshot']['opening_credit_cents'])
            self.assertNotIn('rtc_transition',future['snapshot'])
        # PIS/Cofins remains a separate chain; no automatic conversion.
        self.assertEqual({'pis','cofins'},{r['tax'] for r in self.snapshot()['tax_ledgers']})

    def test_absent_rtc_fields_not_invented_in_import_and_no_automatic_classification(self):
        response=self.client.put(self.scope('').removesuffix('/'),json=self.a|{'regime':'simples_nacional'})
        self.assertEqual(200,response.status_code,response.text)
        doc,batch,xml=self.imported_booked('2027-01',rtc=False)
        self.assertFalse(any('IBSCBS' in k for item in doc['items'] for k in item['taxes']))
        self.assertEqual([],self.snapshot()['tax_assessments'])
        self.assertEqual(doc,self.core.documents(self.a['id'],'2027-01')[0])
        self.assertEqual(xml,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)

    def test_march_reviewed_calculation_still_can_be_finalized(self):
        doc,batch,xml=self.imported_booked('2027-03')
        saved=self.calculation(doc,'cbs','10.40','1000.00','debit')
        self.assertEqual(10400,saved['snapshot']['payable_cents'])
        self.assertNotIn('rtc_transition',saved['snapshot'])
        final=self.finalize(saved,'march-final')
        self.assertEqual(10400,final['snapshot']['payable_cents'])
        self.assertEqual(xml,self.client.get(self.scope(f"/imports/{batch['id']}/original")).content)
        self.assertEqual([],self.snapshot()['titles'])

    def test_legacy_finalization_preserved_but_cannot_be_replayed_or_transported(self):
        self.start('2027-02')
        p=self.memory(period='2027-02',tax='cbs',opening_mode='manual',opening_credit='12.34',opening_reason='Fixture antes da mudança')
        final_payload={'period':'2027-02','reason':'Registro histórico sintético','coverage_reviewed':True,'idempotency_key':'legacy-final'}
        with patch('app.tax_assessment.rtc_test_only',return_value=False),patch('app.tax_ledger.rtc_test_only',return_value=False):
            legacy=self.post('/assessments',p)
            ledger=self.post(f"/assessments/{legacy['id']}/finalize",final_payload)
            self.assertEqual(1234,ledger['snapshot']['carry_credit_cents'])
        before=self.snapshot()
        self.post('/assessments',p,409)
        self.post(f"/assessments/{legacy['id']}/finalize",final_payload,409)
        memory=self.client.get(self.scope('/assessments?period=2027-02')).json()[0]
        self.assertTrue(memory['rtc_test_period'])
        self.assertFalse(memory['eligible_for_finalization'])
        self.assertTrue(memory['stale'])
        entries=self.client.get(self.scope('/tax-ledgers?period=2027-02')).json()
        self.assertTrue(entries[0]['stale'])
        self.assertEqual(0,entries[0]['carry_credit_cents'])
        self.assertEqual(1234,entries[0]['historical_recorded_balances']['carry_credit_cents'])
        self.assertEqual(1234,entries[0]['snapshot']['carry_credit_cents'])
        from app.integration_resources import page
        with self.core.db.read(snapshot=True) as conn:
            integration=page(conn,self.a['id'],'tax-ledgers',item=ledger['id'])['items'][0]
        self.assertEqual(0,integration['carry_credit_cents'])
        self.assertEqual(1234,integration['historical_recorded_balances']['carry_credit_cents'])
        self.assertTrue(integration['rtc_test_period'])
        # Legacy trial lock cannot prevent new read-only scenario or ordinary documents.
        self.post('/assessments/preview',p|{'idempotency_key':'new-scene'})
        report=self.client.get(self.scope(f"/tax-ledgers/{ledger['id']}/report")).json()
        self.assertEqual(0,report['totals']['carry_credit_cents'])
        self.assertIn('Histórico não exigível',report['scope_note'])
        book=self.client.get(self.scope('/business-reports/fiscal-assessments?start=2027-02-01&end=2027-02-28')).json()
        self.assertEqual([],book['rows'])
        self.assertEqual(1,book['totals']['historical_rtc_trials_excluded'])
        self.start('2027-03')
        previous=self.client.get(self.scope('/tax-ledgers/previous?period=2027-03&tax=cbs')).json()
        self.assertTrue(previous['stale'])
        self.assertEqual(0,previous['carry_credit_cents'])
        self.assertTrue(previous['historical_test_excluded'])
        current=self.post('/assessments/preview',self.memory(period='2027-03',tax='cbs'))['snapshot']
        self.assertEqual(0,current['opening_credit_cents'])
        self.assertEqual('historical_test_excluded',current['opening_source']['type'])
        self.assertIsNone(current['opening_source']['ledger_id'])
        self.assertEqual(ledger['id'],current['opening_source']['historical_ledger_id'])
        self.assertEqual(before,self.snapshot())


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'),'Exige PostgreSQL de testes.')
class PostgresRTCTransitionTests(PostgresFixture,RTCTransitionTests):
    pass
