"""Service corrections retain numeric CSV signs without changing text protection."""
import csv
from io import StringIO
import unittest

from test_service_register_postgres import Harness, event, note


class ServiceCsvAmountTests(Harness):
    def test_correction_csv_keeps_negative_amounts_and_escapes_text(self):
        self.configure('outgoing')
        raw = note(52).replace(b'TOMADOR SINTETICO', b'=1+2')
        self.upload(raw, 'original.xml')
        document_id = self.confirm(self.rows())[0]['document_id']
        self.integrate([document_id])
        self.upload(event(52), 'cancelamento.xml')
        row, = self.rows()
        self.post('/service-books/correct', dict(document_id=document_id, revision=row['revision'],
                  date='2026-12-02', reason='Cancelamento sintético'))
        path = self.scope('/service-books/reports/reconciliation?period=2026-12')
        response = self.client.get(path)
        self.assertEqual(200, response.status_code, response.text)
        expected, = response.json()['rows']
        self.assertEqual('=1+2', expected['partner_name'])
        self.assertEqual((-10000, -10000, 0, -200), (
            expected['referencia_cents'], expected['contabil_cents'],
            expected['diferenca_cents'], expected['iss_withheld_cents']))
        exported = self.client.get(path + '&format=csv')
        self.assertEqual(200, exported.status_code, exported.text)
        csv_row, = csv.DictReader(StringIO(exported.content.decode('utf-8-sig')), delimiter=';')
        self.assertEqual("'=1+2", csv_row['Contraparte'])
        self.assertEqual('-100,00', csv_row['Valor contábil'])
        self.assertEqual('-100,00', csv_row['Fiscal líquido de descontos'])
        self.assertEqual('-100,00', csv_row['Contábil'])
        self.assertEqual('-2,00', csv_row['ISS retido'])
        self.assertEqual('0,00', csv_row['Diferença'])
        self.assertEqual('', csv_row['IRRF'])
        self.assertEqual(response.json(), self.client.get(path).json())
