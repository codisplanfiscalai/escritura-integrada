"""Centers with the same display name must remain traceable in all outputs."""
import csv
from io import BytesIO, StringIO
import unittest

from openpyxl import load_workbook
from pypdf import PdfReader
import test_core as base


class CenterReportTests(unittest.TestCase):
    for name in ('setUp', 'tearDown', 'scope', 'activate', 'create_company', 'journal'):
        locals()[name] = getattr(base.CoreApiTests, name)

    def test_homonymous_centers_keep_identity_in_consolidated_reports(self):
        centers = {}
        for code, value in (('CC001','7.89'),('CC002','15.00')):
            response = self.client.post(self.scope('/cost-centers'),
                                        json={'code':code,'name':'Administrativo compartilhado'})
            self.assertEqual(201,response.status_code,response.text)
            centers[code] = response.json()['id']
            posting = self.client.post(self.scope('/journals'),json=self.journal(code,value,center=centers[code]))
            self.assertEqual(201,posting.status_code,posting.text)
        for kind in ('consolidated-diary','cost-centers'):
            with self.subTest(kind=kind):
                url = self.scope(f'/business-reports/{kind}?start=2026-11-01&end=2026-11-30')
                response = self.client.get(url)
                self.assertEqual(200,response.status_code,response.text)
                report = response.json()
                by_code = {r['cost_center_code']:r for r in report['rows'] if r['debit_cents']}
                self.assertEqual(centers,{k:r['cost_center_id'] for k,r in by_code.items()})
                self.assertEqual([789,1500],[by_code[k]['debit_cents'] for k in centers])
                self.assertEqual(2289,report['totals']['debit_cents'])
                self.assertEqual(2289,report['totals']['credit_cents'])
                filtered = self.client.get(url + f"&cost_center_id={centers['CC001']}").json()
                self.assertEqual(789,filtered['totals']['debit_cents'])
                self.assertEqual({'CC001'},{r['cost_center_code'] for r in filtered['rows']})
                pdf = self.client.get(url + '&format=pdf')
                self.assertEqual(200,pdf.status_code)
                text = '\n'.join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
                for expected in ('CC001','CC002','7,89','15,00'):
                    self.assertIn(expected,text)
                csv_response = self.client.get(url + '&format=csv')
                self.assertEqual(200,csv_response.status_code)
                csv_rows = list(csv.DictReader(StringIO(csv_response.content.decode('utf-8-sig')),delimiter=';'))
                self.assertEqual(set(centers),{r['cost_center_code'] for r in csv_rows if r['cost_center_code']})
                excel = self.client.get(url + '&format=xlsx')
                self.assertEqual(200,excel.status_code)
                workbook = load_workbook(BytesIO(excel.content),read_only=True)
                try:
                    headers, *rows = workbook['Valores em centavos'].values
                    records = [dict(zip(headers, row)) for row in rows]
                    self.assertEqual(centers,{r['cost_center_code']:r['cost_center_id'] for r in records if r['debit_cents']})
                finally:
                    workbook.close()
                self.assertEqual(report,self.client.get(url).json())
