"""Cadastro e consumo dos vínculos pelas exportações fiscais."""
import base64
import os
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from app.api import create_app
from app.core import cnpj_digits
from app.sped_generator.bookkeeping import generate_nfce_block_c
from tests.test_postgres_operational import PostgresFixture as _PostgresFixture
from test_sped_bookkeeping import COMPANY, OPTIONS, document, records

DSN = os.environ.get('ESCRITURA_POSTGRES_TEST_DSN')


class AccountingOfficeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.app = create_app(self.tmp)
        self.client = self.enterContext(TestClient(self.app))
        setup = self.client.post('/api/setup', json={'username': 'gestor', 'password': 'Senha-ficticia-123!'})
        self.assertEqual(200, setup.status_code, setup.text)
        self.client.headers['X-CSRF-Token'] = setup.json()['csrf_token']

    def company(self, name, code, **fields):
        root = f'{int(code):08}0001'
        return self.assert_response(self.client.post('/api/companies', json={
            'name': name, 'code': code, 'regime': 'outros', 'tax_id': root + cnpj_digits(root),
            'state': 'SP', 'ibge': '3550308', 'postal_code': '01001000', 'email': 'contato@example.invalid',
        } | fields), 201)

    def assert_response(self, response, status):
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def directory(self, office_ids, expected, status=200):
        response = self.client.put('/api/accounting-offices', json={
            'company_ids': office_ids, 'expected_company_ids': expected,
        })
        return self.assert_response(response, status)

    def test_company_scoped_assignment_reaches_fiscal_files_and_snapshots(self):
        office = self.company('Escritório Ação', '11', address='Praça da Sé', number='3')
        second = self.company('Outro escritório', '12')
        self.directory([office['id'], second['id']], [])
        self.assertEqual('stale_accounting_offices', self.directory([], [], 409)['code'])
        client = self.company('Cliente fiscal', '13')
        self.assert_response(self.client.post('/api/context', json={'company_id': client['id'], 'period': '2026-11'}), 200)
        accountant = self.assert_response(self.client.post(f"/api/companies/{client['id']}/registrations/accountant", json={
            'name': 'Ana Contadora', 'tax_id': '52998224725',
            'data': {'crc': 'SP123456O0', 'crc_state': 'SP', 'category': 'accountant', 'ibge': '3550308'},
        }), 201)
        options = self.assert_response(self.client.get(f"/api/companies/{client['id']}/accounting-responsibility-options"), 200)
        self.assertEqual({office['id'], second['id']}, {item['company_id'] for item in options['offices']})
        self.assertEqual([accountant['id']], [item['id'] for item in options['accountants']])

        assignment = {'office_company_id': office['id'], 'accountant_id': accountant['id']}
        path = f"/api/companies/{client['id']}"
        response = self.client.put(path, json={'version': client['version'], 'name': 'Mudança sem sucesso',
            'accounting_responsibility': assignment | {'office_company_id': client['id']}})
        self.assertEqual('accounting_office_missing', self.assert_response(response, 422)['code'])
        updated = self.assert_response(self.client.put(path, json={'version': client['version'],
            'accounting_responsibility': assignment}), 200)
        self.assertEqual('Cliente fiscal', updated['name'])
        listing = self.assert_response(self.client.get('/api/companies'), 200)
        saved = next(item['accounting_responsibility'] for item in listing if item['id'] == client['id'])
        self.assertEqual('Escritório Ação', saved['office_name'])
        self.assertEqual('Ana Contadora', saved['accountant_name'])
        self.assertEqual('accounting_office_in_use', self.directory([second['id']], [office['id'], second['id']], 409)['code'])

        response = self.client.post(path + '/sped-generator/bookkeeping-block-c', json={'period': '2026-11'} | OPTIONS)
        fiscal = self.assert_response(response, 200)
        raw = base64.b64decode(fiscal['content_base64']).decode('latin-1')
        self.assertIn(f"|0100|Ana Contadora|52998224725|SP123456O0|{office['tax_id']}|", raw)
        self.assertIn('|0990|4|', raw)
        self.assertIn('|C990|2|', raw)
        from app.sped_generator.contributions_snapshot import contributions_snapshot
        from app.sped_generator.ecd_snapshot import accounting_snapshot
        for result in (contributions_snapshot(self.app.state.core, client['id'], '2026-11'),
                       accounting_snapshot(self.app.state.core, client['id'], '2026-11-01', '2026-11-30')):
            data = result['snapshot']['accounting_responsibility']
            self.assertEqual(office['tax_id'], data['office']['tax_id'])
            self.assertEqual('SP123456O0', data['accountant']['crc'])
        self.assert_response(self.client.put(path, json={'version': updated['version'],
            'accounting_responsibility': {'office_company_id': None, 'accountant_id': None}}), 200)
        self.directory([second['id']], [office['id'], second['id']])
        other = self.company('Cliente novo', '14', accounting_responsibility={'office_company_id': second['id']})
        listing = self.assert_response(self.client.get('/api/companies'), 200)
        self.assertEqual(second['id'], next(item for item in listing if item['id'] == other['id'])
                         ['accounting_responsibility']['office_company_id'])


    def test_global_defaults_apply_to_new_and_existing_companies_with_overrides(self):
        office = self.company('Padrão', '21')
        alternate = self.company('Alternativo', '22')
        customer = self.company('Existente', '23')
        self.directory([office['id'], alternate['id']], [])
        path = f"/api/companies/{customer['id']}"
        self.assert_response(self.client.post('/api/context', json={'company_id': customer['id'], 'period': '2026-11'}), 200)
        professional = self.assert_response(self.client.post(path + '/registrations/accountant', json={
            'name': 'Conta Padrão', 'tax_id': '52998224725',
            'data': {'crc': 'SP123456O0', 'crc_state': 'SP', 'category': 'accountant', 'ibge': '3550308'},
        }), 201)
        self.assert_response(self.client.put('/api/accounting-offices/defaults', json={
            'office_company_id': office['id'], 'accountant_id': professional['id'],
        }), 200)
        new = self.company('Novo', '24', accounting_responsibility={'office_company_id': alternate['id']})
        listing = {item['id']: item['accounting_responsibility'] for item in self.client.get('/api/companies').json()}
        self.assertTrue(listing[customer['id']]['office_default'])
        self.assertEqual('Padrão', listing[customer['id']]['office_name'])
        self.assertTrue(listing[new['id']]['accountant_default'])
        self.assertFalse(listing[new['id']]['office_default'])
        self.assertEqual('Alternativo', listing[new['id']]['office_name'])
        exported = self.assert_response(self.client.post(path + '/sped-generator/bookkeeping-block-c',
                                                        json={'period': '2026-11'} | OPTIONS), 200)
        raw = base64.b64decode(exported['content_base64']).decode('latin-1')
        self.assertIn(f"|0100|Conta Padrão|52998224725|SP123456O0|{office['tax_id']}|", raw)
        self.assertEqual('accounting_office_in_use', self.directory([alternate['id']], [office['id'], alternate['id']], 409)['code'])


@unittest.skipUnless(DSN, 'Requer servidor descartável PostgreSQL 17')
class PostgresAccountingOfficeTests(_PostgresFixture, AccountingOfficeTests):
    pass


class AccountingOfficeExportTests(unittest.TestCase):
    def test_operational_consolidation_keeps_0100_and_rebuilds_both_block_counts(self):
        data = {'office': {'tax_id': '12345678000195', 'ibge': '3550308'},
                'accountant': {'name': 'Ana Contadora', 'cpf': '52998224725', 'crc': 'SP123456O0',
                               'crc_state': 'SP', 'active': True, 'email': 'ana@example.invalid'}}
        result = generate_nfce_block_c([document(1), document(2)], company=COMPANY, competence='2026-11',
            options=OPTIONS | {'consolidate_nfce': True}, responsibility=data)
        self.assertEqual('52998224725', records(result, '0100')[0][2])
        self.assertEqual([['0990', '5']], records(result, '0990'))
        self.assertEqual([['C990', '5']], records(result, 'C990'))
        data['accountant']['active'] = False
        result = generate_nfce_block_c([], company=COMPANY, competence='2026-11', options=OPTIONS, responsibility=data)
        self.assertFalse(records(result, '0100'))
        self.assertTrue(any(w['code'] == 'ACCOUNTANT_FIELD_INVALID' and w['field'] == 'CPF'
                            for w in result['warnings']))


if __name__ == '__main__':
    unittest.main()
