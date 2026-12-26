"""Exercise the A1 HTTP upload and administrative download with synthetic passwords."""
import json
import ssl
import unicodedata
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization.pkcs12 import PBES, serialize_key_and_certificates

import test_reception_vault as base
from test_postgres_operational import DSN, PostgresFixture


class ExactPasswordTests(unittest.TestCase):
    baseSetUp = base.VaultTests.baseSetUp
    tearDownBase = base.VaultTests.tearDownBase
    create_company = base.VaultTests.create_company
    activate = base.VaultTests.activate
    scope = base.VaultTests.scope
    setUp = base.VaultTests.setUp
    tearDown = base.VaultTests.tearDown

    def test_http_preserves_unicode_and_spaces_in_modern_and_legacy_p12(self):
        password = '  A1 sintético-çã  '
        upload = self.scope('/reception-credential')
        download = f"/api/certificates/{self.a['id']}/download"
        for version, algorithm, mac in (
            (0, PBES.PBESv2SHA256AndAES256CBC, hashes.SHA256()),
            (1, PBES.PBESv1SHA1And3KeyTripleDESCBC, hashes.SHA1()),
        ):
            with self.subTest(container=algorithm):
                protection = (serialization.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(20000)
                              .key_cert_algorithm(algorithm).hmac_hash(mac).build(password.encode()))
                raw = serialize_key_and_certificates(b'SYNTHETIC', self.key, self.cert, None, protection)
                data = {'password': password, 'options': json.dumps(self.options | {'version': version})}
                response = self.client.post(upload, data=data, files={'certificate': ('synthetic.p12', raw)})
                self.assertEqual(200, response.status_code, response.text)
                self.assertEqual(version + 1, response.json()['version'])
                self.assertNotIn('ciphertext', response.text)
                for provider, environment in (
                    ('nfe_distribution', 'homologation'), ('nfse_adn', 'restricted_production'),
                ):
                    identity = self.vault.load(self.a['id'], base.MATRIX, provider, environment)
                    self.assertEqual(base.MATRIX, identity.tax_id)
                    self.assertTrue(identity.context.check_hostname)
                    self.assertEqual(ssl.CERT_REQUIRED, identity.context.verify_mode)
                    self.assertGreaterEqual(identity.context.minimum_version, ssl.TLSVersion.TLSv1_2)
                for wrong in (password.strip(), unicodedata.normalize('NFD', password)):
                    self.assertNotEqual(password, wrong)
                    bad = self.client.post(download, json={'version': version + 1, 'password': wrong})
                    self.assertEqual(403, bad.status_code)
                    self.assertNotEqual(raw, bad.content)
                ok = self.client.post(download, json={'version': version + 1, 'password': password})
                self.assertEqual(200, ok.status_code)
                self.assertEqual('no-store', ok.headers['cache-control'])
                self.assertEqual(raw, ok.content)


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL')
class PostgresExactPasswordTests(PostgresFixture, ExactPasswordTests):
    pass
