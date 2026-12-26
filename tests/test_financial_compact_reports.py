"""Financial reports: native compact output preserves the query and cash signs."""
import unittest
from io import BytesIO
from pypdf import PdfReader
from openpyxl import load_workbook
import test_core as base
from tests import test_postgres_operational as pg


class FinancialReports(unittest.TestCase):
    for name in ('setUp', 'tearDown', 'scope', 'activate', 'create_company', 'journal', 'title'):
        locals()[name] = getattr(base.CoreApiTests, name)

    def report(self, kind, extra=''):
        return self.scope(f'/business-reports/{kind}?start=2026-11-01&end=2026-12-31'+extra)

    def test_financial_and_partner_reports_preserve_values_and_filter(self):
        payable=self.title('100.00')
        receivable=self.title('200.00','receivable')
        res=self.client.post(self.scope(f'/titles/{payable["id"]}/settle'),json={
            'date':'2026-11-07','amount':'40.00','interest':'2.00','discount':'1.00',
            'reason':'Baixa teste','idempotency_key':'report-baixa'})
        self.assertEqual(200,res.status_code,res.text)
        for kind in ('financial','partners'):
            url=self.report(kind,'&direction=payable&first_page=8')
            data=self.client.get(url).json()
            self.assertEqual('internal-'+kind,data['model'])
            self.assertEqual([payable['id']],[r['title_id'] for r in data['rows']])
            self.assertEqual({'amount_cents':10000,'paid_cents':4000,'balance_cents':6000},data['totals'])
            self.assertIn('atuais',data['scope_note'])
            pdf=self.client.get(url+'&format=pdf&purpose=print')
            self.assertEqual(200,pdf.status_code,pdf.text[:200] if pdf.status_code!=200 else '')
            self.assertTrue(pdf.headers['content-disposition'].startswith('inline'))
            pages=PdfReader(BytesIO(pdf.content)).pages
            text='\n'.join(p.extract_text() for p in pages)
            for word in ('Folha: 00008','10/12/2026','100,00','40,00','60,00','A pagar','Parcial'):
                self.assertIn(word,text)
            self.assertNotIn('60,00 D',text)
            for page in pages:
                self.assertIn('CNPJ/CPF:',page.extract_text())
            workbook=load_workbook(BytesIO(self.client.get(url+'&format=xlsx').content),read_only=True)
            header,*records=workbook['Valores em centavos'].values
            self.assertEqual(6000,dict(zip(header,records[0]))['balance_cents'])
            workbook.close()
            self.assertEqual(data,self.client.get(url).json())
            both=self.client.get(self.report(kind)).json()
            self.assertEqual([payable['id'],receivable['id']],[r['title_id'] for r in both['rows']])
            self.assertEqual(26000,both['totals']['balance_cents'])

    def test_financial_models_respect_read_print_export_separation(self):
        from fastapi.testclient import TestClient
        cid=self.a['id']
        permissions=[{'company_id':cid,'routine':'financial.reports','action':action,'effect':'allow'}
                     for action in ('read','print')]
        user=self.client.post('/api/users',json={'username':'financial-reader','password':'Senha-teste-12345',
            'role':'custom','company_ids':[cid],'permissions':permissions})
        self.assertEqual(201,user.status_code,user.text)
        with TestClient(self.app) as client:
            login=client.post('/api/login',json={'username':'financial-reader','password':'Senha-teste-12345'})
            client.headers['X-CSRF-Token']=login.json()['csrf_token']
            ctx=client.post('/api/context',json={'company_id':cid,'module':'financial','period':'2026-11'})
            self.assertEqual(200,ctx.status_code,ctx.text)
            catalog=client.get(self.scope('/report-models?module=financial'))
            self.assertEqual(200,catalog.status_code,catalog.text)
            self.assertEqual({'financial','cash-flow','partners'},{m['kind'] for m in catalog.json()})
            for kind in ('financial','cash-flow','partners'):
                url=self.report(kind)
                self.assertEqual(200,client.get(url).status_code)
                self.assertEqual(200,client.get(url+'&format=pdf&purpose=print').status_code)
                self.assertEqual(403,client.get(url+'&format=pdf').status_code)
                self.assertEqual(403,client.get(url+'&format=xlsx').status_code)
            self.assertEqual(403,client.get(self.report('trial-balance')).status_code)

    def test_cash_signs_and_reversal_are_realized_not_due_dates(self):
        title=self.title('100.00')
        paid=self.client.post(self.scope(f'/titles/{title["id"]}/settle'),json={
          'date':'2026-11-07','amount':'40.00','interest':'2.00','discount':'1.00',
          'reason':'Baixa teste','idempotency_key':'cash-baixa'})
        self.assertEqual(200,paid.status_code,paid.text)
        sid=paid.json()['settlement']['id']
        rev=self.client.post(self.scope(f'/settlements/{sid}/reverse'),json={
          'date':'2026-11-08','reason':'Estorno teste','idempotency_key':'cash-estorno'})
        self.assertEqual(200,rev.status_code,rev.text)
        url=self.report('cash-flow')
        data=self.client.get(url).json()
        self.assertEqual([-4100,4100],[r['cash_cents'] for r in data['rows']])
        self.assertEqual({'cash_cents':0},data['totals'])
        pdf=self.client.get(url+'&format=pdf')
        self.assertEqual(200,pdf.status_code)
        text='\n'.join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
        for word in ('07/11/2026','08/11/2026','Baixa','Estorno','-41,00','0,00'):
            self.assertIn(word,text)
        self.assertEqual(data,self.client.get(url).json())


@unittest.skipUnless(pg.DSN,'Requires real disposable PostgreSQL')
class FinancialReportsPG(pg.PostgresFixture, FinancialReports):
    pass
