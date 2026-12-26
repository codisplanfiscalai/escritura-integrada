"""Synthetic XML only; reduction fields are not evidence of fiscal entitlement."""
import os
from pathlib import Path
import unittest
from io import BytesIO
from lxml import etree
from openpyxl import load_workbook
from pypdf import PdfReader
from app.auditor_engine.catalog import CatalogSnapshot
from app.auditor_engine.xml_parser import parse_invoice
from tests.test_postgres_operational import PostgresFixture
import test_auditor_integration as audit
from hashlib import sha256

NS={'n':'http://www.portalfiscal.inf.br/nfe'}
def xml(tax_id='99999999000191', flag='2', ibs=None, cbs='90000.00', issue='2027-03', special=False, wrong=False):
    root=etree.fromstring((Path(__file__).parent/'fixtures/auditor_demo.xml').read_bytes().replace(b'99999999000191',tax_id.encode()))
    def node(path):return root.find(path,NS)
    def add(parent,name,value=None):
        e=etree.SubElement(parent,'{'+NS['n']+'}'+name);e.text=value;return e
    def put(path,value):node(path).text=value
    put('.//n:dhEmi',issue+'-15T10:00:00-03:00')
    put('.//n:gIBSCBS/n:vBC','110000.00')
    put('.//n:pCBS','10.4000')
    put('.//n:pIBSUF','0.0500')
    put('.//n:pIBSMun','0.0500')
    put('.//n:vIBSUF','55.00')
    put('.//n:vIBSMun','55.00')
    put('.//n:vIBS','0.00' if wrong else '110.00')
    put('.//n:vCBS','2080.00')
    if flag is not None:add(node('.//n:prod'),'indBemMovelUsado',flag)
    if ibs is not None or cbs is not None:
        group=add(node('.//n:gIBSCBS'),'gRedBC')
        if ibs is not None:add(group,'vRedBCIBS',ibs)
        if cbs is not None:add(group,'vRedBCCBS',cbs)
    if special:add(node('.//n:gCBS'),'gRed')
    ref=add(node('.//n:det'),'DFeReferenciado')
    add(ref,'chaveAcesso','3'*44);add(ref,'nItem','17')
    return etree.tostring(root)

class CapitalParserTests(unittest.TestCase):
    def parse(self,**kw):
        document,findings=parse_invoice(xml(**kw),'fixture','fixture',CatalogSnapshot(None),'99999999000191')
        item=document['items'][0]
        return item, item['details'].get('capital_reduction'), {f['rule_code'] for f in findings}

    def test_cbs_reduction_does_not_reduce_ibs(self):
        i,e,f=self.parse()
        self.assertEqual({'IBS':'110000.00','CBS':'20000.00'},e['effective_bases'])
        self.assertEqual('2080.00',e['comparison']['vCBS']['recalculated'])
        self.assertEqual('110.00',e['comparison']['vIBS']['recalculated'])
        self.assertTrue(all(v['within_tolerance'] for v in e['comparison'].values()))
        self.assertIsNone(e['declared']['vRedBCIBS'])
        self.assertEqual('17',e['references'][0]['item_number'])
        self.assertFalse(e['benefit_validated'])
        self.assertEqual('unsupported_special',i['calculation_scope'])
        self.assertIsNone(i['cbs_recalculated'])
        self.assertNotIn('IBS-CBS-VALUE-001',f)
        self.assertNotIn('UB16-10-BASE-001',f)

    def test_two_independent_amounts_and_explicit_zero(self):
        _,e,_=self.parse(ibs='50000.00',cbs='0.00',flag='3')
        self.assertEqual({'IBS':'60000.00','CBS':'110000.00'},e['effective_bases'])
        self.assertEqual('0.00',e['declared']['vRedBCCBS'])
        self.assertEqual('60.00',e['comparison']['vIBS']['recalculated'])
        self.assertEqual('11440.00',e['comparison']['vCBS']['recalculated'])

    def test_incomplete_and_special_not_recalculated(self):
        for kw in [{'flag':None}, {'flag':'1'}, {'flag':'9'}, {'ibs':'110000.01'},
                   {'cbs':'-1.00'}, {'cbs':'bad'}, {'cbs':None}, {'special':True}]:
            with self.subTest(kw=kw):
                i,e,f=self.parse(**kw)
                self.assertEqual('not_recalculated',e['scope'])
                self.assertNotIn('comparison',e)
                self.assertIsNone(i['ibs_recalculated'])
                self.assertIn('CAPITAL-BASE-FIELDS-001',f)

    def test_duplicate_reduction_and_wrong_model_remain_diagnostic(self):
        for mutation in ('duplicate','wrong_model','no_base','unknown_group'):
            with self.subTest(mutation=mutation):
                root=etree.fromstring(xml())
                group=root.find('.//n:gRedBC',NS)
                if mutation=='duplicate':
                    etree.SubElement(group,'{'+NS['n']+'}vRedBCCBS').text='1.00'
                elif mutation=='wrong_model':
                    root.find('.//n:mod',NS).text='65'
                elif mutation=='no_base':
                    b=root.find('.//n:gIBSCBS/n:vBC',NS);b.getparent().remove(b)
                else:
                    etree.SubElement(root.find('.//n:gIBSCBS',NS),'{'+NS['n']+'}gTribRegular')
                d,f=parse_invoice(etree.tostring(root),'fixture','fixture',CatalogSnapshot(None),'99999999000191')
                i=d['items'][0];e=i['details']['capital_reduction']
                self.assertEqual('not_recalculated',e['scope'])
                self.assertTrue(e['issues'])
                self.assertNotIn('comparison',e)
                self.assertIsNone(i['ibs_recalculated'])
                self.assertTrue(any(x['rule_code']=='CAPITAL-BASE-FIELDS-001' for x in f))

    def test_test_period_and_explicit_zero_ibs(self):
        i,e,f=self.parse(issue='2027-02',wrong=True)
        self.assertEqual('0.00',i['ibs_xml'])
        self.assertIn('teste',e['period_note'])
        self.assertFalse(e['comparison']['vIBS']['within_tolerance'])
        self.assertIn('CAPITAL-BASE-VALUE-001',f)

    def test_used_good_indicator_is_preserved_separately(self):
        i,e,f=self.parse(flag='1',cbs=None)
        self.assertEqual('1',e['indBemMovelUsado'])
        self.assertEqual('evidence_only',e['scope'])
        self.assertNotIn('CAPITAL-BASE-FIELDS-001',f)
        self.assertTrue(i['used_movable_good'])

class CapitalAuditHTTP(unittest.TestCase):
    setUp=audit.AuditorIntegrationTests.setUp
    tearDown=audit.AuditorIntegrationTests.tearDown
    scope=audit.AuditorIntegrationTests.scope
    create_company=audit.AuditorIntegrationTests.create_company
    activate=audit.AuditorIntegrationTests.activate
    document=audit.AuditorIntegrationTests.document
    xml=audit.AuditorIntegrationTests.xml
    submit=audit.AuditorIntegrationTests.submit

    def test_audit_pdf_excel_snapshot_no_posts(self):
        raw=xml(self.a['tax_id'])
        self.core.create_exercise(self.a['id'],{'module':'fiscal','year':2027,'reason':'Exercício sintético'},'Teste')
        self.activate(self.a['id'],'2027-03')
        before=self.core.documents(self.a['id'])
        job=self.submit(raw,start='2027-03-01',end='2027-03-31',key='capital')
        self.assertEqual('completed',job['status'],job['error'])
        doc=job['result']['documents'][0]
        self.assertEqual(sha256(raw).hexdigest(),doc['normalized']['xml_sha256'])
        self.assertEqual(before,self.core.documents(self.a['id']))
        from app.auditor_results import analytics
        self.assertEqual(0,analytics(job['result']['documents'],job['findings'])['comparable_items'])
        response=self.client.get(self.scope(f"/auditor/jobs/{job['id']}/report?format=xlsx"))
        self.assertEqual(200,response.status_code,response.text[:100] if response.status_code!=200 else '')
        book=load_workbook(BytesIO(response.content),data_only=True)
        sheet=book['Redução de base IBS CBS']
        self.assertEqual('visible',sheet.sheet_state)
        self.assertIsNone(sheet['F2'].value)
        self.assertEqual(90000,sheet['G2'].value)
        self.assertEqual(110000,sheet['H2'].value)
        self.assertEqual(20000,sheet['H5'].value)
        self.assertEqual(2080,sheet['K5'].value)
        self.assertIsNone(book['IBS e CBS']['K2'].value)
        response=self.client.get(self.scope(f"/auditor/jobs/{job['id']}/report?format=pdf"))
        self.assertEqual(200,response.status_code)
        pdf=' '.join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)
        self.assertIn('benefício não validado',pdf)
        self.assertIn('110.000,00',pdf)
        self.assertIn('20.000,00',pdf)
        self.activate(self.b['id'])
        self.assertNotEqual(200,self.client.get(self.scope(f"/auditor/jobs/{job['id']}",self.b['id'])).status_code)

    def test_intake_nominal_rule_never_fills_capital_without_group(self):
        from app.intake_rules import evaluate
        from app.assisted_store import BETA
        from app.importers import _xml_tree
        self.core.save_rule(self.a['id'],{'name':'Sintética','tax':'CBS','rate':'9','valid_from':'2026-01-01',
              'status':'validated','source':'Teste','responsible':'Teste'},'Teste')
        with self.core.db.transaction() as conn:
            for flag in ('2','3','9',None,'1'):
                data=xml(self.a['tax_id'],flag=flag,cbs=None,issue='2026-11')
                r=evaluate(conn,self.a['id'],BETA,sha256(data).hexdigest(),_xml_tree(data),'emitido')
                if flag in ('2','3','9'):
                    self.assertIsNone(r[0]['amount'])
                    self.assertIn('indBemMovelUsado',r[0]['reason'])
                else:
                    self.assertEqual(990000,r[0]['amount'])

@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'),'PostgreSQL DSN ausente')
class PostgresCapitalAuditHTTP(PostgresFixture,CapitalAuditHTTP):
    pass
