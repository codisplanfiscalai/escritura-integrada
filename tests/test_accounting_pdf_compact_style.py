"""Style and paper layout contracts; only synthetic figures."""
import unittest
from io import BytesIO
from copy import deepcopy
from pypdf import PdfReader
from app.accounting_report_models import COLUMNS, accounting_pdf
from tests.test_accounting_report_models import fixture, extract


class CompactAccountingStyleTests(unittest.TestCase):
    def test_body_numbers_and_titles_share_balancete_type(self):
        for kind in COLUMNS:
            if kind == 'trial-balance':
                continue
            with self.subTest(kind=kind):
                report = fixture(kind, count=1)
                before = deepcopy(report)
                pdf, _ = accounting_pdf(report, first_page=8)
                reader = PdfReader(BytesIO(pdf))
                runs = []
                for page in reader.pages:
                    page.extract_text(visitor_text=lambda value, cm, tm, font, size:
                                      runs.append((value.strip(), font.get('/BaseFont') if font else None, size)))
                body = [r for r in runs if r[0] == 'Caixa']
                self.assertTrue(body)
                self.assertEqual({'/Courier'}, {r[1] for r in body})
                values = [r for r in runs if r[0] == '123,45']
                self.assertTrue(values)
                self.assertEqual({'/Courier'}, {r[1] for r in values})
                self.assertTrue(any(r[1] == '/Courier-Bold' for r in runs))
                self.assertIn('Folha: 00008', extract(pdf))
                self.assertIn('RASTRO FINAL 1', extract(pdf))
                self.assertEqual(before, report)

    def test_long_section_tables_do_not_duplicate_header_on_same_page(self):
        report = fixture('consolidated-diary', count=401)
        pdf, _ = accounting_pdf(report, first_page=6)
        reader = PdfReader(BytesIO(pdf))
        for n, page in enumerate(reader.pages, 6):
            text = page.extract_text()
            self.assertIn(f'Folha: {n:05d}', text)
            self.assertIn('Empresa: 123 | CNPJ/CPF: 12345678000190', text)
            self.assertLessEqual(text.count('Reg.\n'), 1, f'Cabeçalho repetido folha {n}')
        text = extract(pdf)
        self.assertIn('49.503,45', text)
        for line in range(1, 402):
            self.assertIn(f'RASTRO FINAL {line}\n', text)

    def test_large_diary_amount_stays_on_one_line_in_main_table(self):
        report = fixture('diary', count=1)
        report['rows'][0]['debit_cents'] = 123456789012
        report['rows'][0]['credit_cents'] = 90000000000123456
        report['totals'] = {}
        pdf, _ = accounting_pdf(report)
        page = PdfReader(BytesIO(pdf)).pages[0].extract_text()
        self.assertIn('1.234.567.890,12', page)
        self.assertIn('900.000.000.001.234,56', page)

    def test_long_company_code_keeps_document_id_on_continuation(self):
        report = fixture('diary', count=2)
        report['company_code'] = 'CODIGO' * 60
        report['rows'][0]['history'] = 'Primeira parte ' + 'histórico ' * 300 + 'fim'
        pdf,_=accounting_pdf(report)
        for page in PdfReader(BytesIO(pdf)).pages:
            text = page.extract_text()
            self.assertIn('CNPJ/CPF: 12345678000190',text)
            self.assertIn('...',text)

    def test_empty_account_selection_is_not_printed_as_a_filter(self):
        report = fixture('consolidated-diary', count=1)
        report['filters'] = {'account_ids':[], 'account_selection':[]}
        text = extract(accounting_pdf(report)[0])
        self.assertIn('Filtros: Sem filtros adicionais.',text)
        self.assertNotIn('Contas (IDs): []',text)
