"""Fronteira administrativa e operações S3 em uma instância descartável."""
from io import BytesIO
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app.api import create_app
from app.core import DomainError
from app.minio_manager import BucketAction, MinioManager, Object, parse_xml, validate_key

ROOT = '/api/minio-manager'
ENDPOINT = os.environ.get('ESCRITURA_MINIO_TEST_ENDPOINT')


class MinioManagerAccessTests(unittest.TestCase):
    def test_administrator_session_csrf_and_endpoint_configuration(self):
        with TemporaryDirectory() as data, patch.dict(os.environ, {
            'ESCRITURA_DATABASE_BACKEND': 'sqlite', 'ESCRITURA_MINIO_ENDPOINT': '',
        }):
            with TestClient(create_app(data)) as client:
                self.assertEqual(401, client.get(ROOT).status_code)
                login = client.post('/api/setup', json={'username': 'gestor', 'password': 'Senha-Escritura-123!'})
                self.assertEqual(200, login.status_code, login.text)
                login_body = login.json()
                self.assertFalse(client.get(ROOT).json()['available'])
                credentials = {'access_key': 'operador', 'secret_key': 'fixture'}
                self.assertEqual('invalid_csrf', client.post(ROOT + '/buckets', json=credentials).json()['code'])
                client.headers['x-csrf-token'] = login_body['csrf_token']
                self.assertEqual(409, client.post(ROOT + '/buckets', json=credentials).status_code)
                new_user = client.post('/api/users', json={
                    'username': 'consulta', 'password': 'Senha-consulta-123!', 'role': 'viewer',
                })
                self.assertEqual(201, new_user.status_code, new_user.text)
                session = client.post('/api/login', json={'username': 'consulta', 'password': 'Senha-consulta-123!'})
                self.assertEqual(200, session.status_code, session.text)
                client.headers['x-csrf-token'] = session.json()['csrf_token']
                self.assertEqual(403, client.get(ROOT).status_code)
                self.assertEqual(403, client.post(ROOT + '/bucket-action', json=credentials).status_code)

    def test_invalid_paths_and_xml_entities_are_rejected(self):
        for key in ('../outro', 'a/./b', 'a\\b', 'a\x01b', 'é' * 513):
            with self.assertRaises(DomainError):
                validate_key(key)
        with self.assertRaises(DomainError):
            parse_xml(b'<!DOCTYPE xml [<!ENTITY test "value">]><xml>&test;</xml>')


@unittest.skipUnless(ENDPOINT, 'Requer instância MinIO descartável')
class MinioManagerRealTests(unittest.TestCase):
    def setUp(self):
        self.credential = {'access_key': os.environ['ESCRITURA_MINIO_TEST_KEY'],
                           'secret_key': os.environ['ESCRITURA_MINIO_TEST_SECRET']}
        suffix = uuid4().hex[:12]
        self.protected, self.bucket = 'operacional-' + suffix, 'gestor-' + suffix
        self.tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            'ESCRITURA_DATABASE_BACKEND': 'sqlite', 'ESCRITURA_MINIO_ENDPOINT': ENDPOINT,
            'ESCRITURA_MINIO_BUCKET': self.protected,
            'ESCRITURA_MINIO_ACCESS_KEY': self.credential['access_key'],
            'ESCRITURA_MINIO_SECRET_KEY': self.credential['secret_key'],
            'ESCRITURA_MINIO_MANAGER_ACCESS_KEY': '', 'ESCRITURA_MINIO_MANAGER_SECRET_KEY': '',
        }))
        self.minio = MinioManager.from_env()
        self.minio.bucket_action(BucketAction( bucket=self.protected, action='create'))
        self.addCleanup(self.remove_fixture)
        self.client = self.enterContext(TestClient(create_app(self.tmp)))
        login = self.client.post('/api/setup', json={'username': 'gestor', 'password': 'Senha-Escritura-123!'})
        self.assertEqual(200, login.status_code, login.text)
        self.client.headers['x-csrf-token'] = login.json()['csrf_token']

    def remove_fixture(self):
        self.minio.bucket_action(BucketAction( bucket=self.protected, action='delete'))

    def post(self, path, expected=200, **params):
        result = self.client.post(ROOT + path, json=params)
        self.assertEqual(expected, result.status_code, result.text)
        return result

    def upload(self, key, content, expected=200, bucket=None):
        result = self.client.post(ROOT + '/upload', data={'bucket': bucket or self.bucket, 'key': key},
                                  files={'file': ('fixture.txt', content, 'text/plain')})
        self.assertEqual(expected, result.status_code, result.text)
        return result.json()

    def test_streaming_upload_and_batch_delete(self):
        keys = ['lotes/arquivo + 100%.bin', 'lotes/outro & menor.bin']
        self.addCleanup(lambda: [self.minio.delete(Object(bucket=self.protected, key=key)) for key in keys])
        large = b'a' * (25 * 1024 * 1024)
        for key, content in zip(keys, (large, b'outro')):
            payload = self.client.post(ROOT + '/upload-stream', params={'bucket': self.protected, 'key': key},
                                       content=content, headers={'content-type': 'application/octet-stream'})
            self.assertEqual(200, payload.status_code, payload.text)
            self.assertEqual(len(content), payload.json()['size'])
        duplicate = self.client.post(ROOT + '/upload-stream', params={'bucket': self.protected, 'key': keys[0]},
                                     content=b'substituir', headers={'content-type': 'application/octet-stream'})
        self.assertEqual(409, duplicate.status_code, duplicate.text)
        self.post('/delete-objects', 422, bucket=self.protected, keys=keys, confirmation='outro')
        result = self.post('/delete-objects', bucket=self.protected, keys=keys, confirmation=self.protected).json()
        self.assertCountEqual(keys, result['deleted'])
        self.assertEqual([], result['errors'])
        self.post('/metadata', 404, bucket=self.protected, key=keys[0])

    def test_export_and_import_preserve_keys_and_existing_objects(self):
        key = 'origem/relatório + 100%.txt'
        self.upload(key, b'origem', bucket=self.protected)
        self.addCleanup(self.minio.delete, Object(bucket=self.protected, key=key))
        archive = self.client.get(ROOT + '/backup', params={'bucket': self.protected, 'prefix': 'origem/'})
        self.assertEqual(200, archive.status_code, archive.text if not archive.is_success else '')
        with ZipFile(BytesIO(archive.content)) as bundle:
            self.assertEqual(b'origem', bundle.read(key))
        restored_key = 'destino/' + key
        self.addCleanup(self.minio.delete, Object(bucket=self.protected, key=restored_key))

        def restore(content):
            return self.client.post(ROOT + '/restore', data={'bucket': self.protected, 'prefix': 'destino'},
                                    files={'file': ('arquivo.zip', content)})
        self.assertEqual({'imported': 1, 'existing': 0}, restore(archive.content).json())
        self.assertEqual({'imported': 0, 'existing': 1}, restore(archive.content).json())
        self.assertEqual(b'origem', self.post('/download', bucket=self.protected, key=restored_key).content)
        copied_key = 'copia/relatorio.txt'
        self.addCleanup(self.minio.delete, Object(bucket=self.protected, key=copied_key))
        copy = {'bucket': self.protected, 'key': restored_key, 'target_bucket': self.protected, 'target_key': copied_key}
        self.post('/copy-object', **copy)
        self.post('/copy-object', 409, **copy)
        self.assertEqual(b'origem', self.post('/download', bucket=self.protected, key=copied_key).content)
        malformed = BytesIO()
        with ZipFile(malformed, 'w') as bundle:
            bundle.writestr('../fora', 'ignorar')
        self.assertEqual(422, restore(malformed.getvalue()).status_code)

    def test_bucket_object_and_version_workflow_with_managed_credentials(self):
        self.assertTrue(self.client.get(ROOT).json()['available'])
        names = self.post('/buckets').json()['buckets']
        self.assertTrue(next(item for item in names if item['name'] == self.protected)['operational'])
        self.post('/bucket-action', bucket=self.bucket, action='create')
        self.upload('arquivo', b'operacional', bucket=self.protected)
        self.post('/delete-object', bucket=self.protected, key='arquivo', confirmation='arquivo')
        self.post('/folder', 422, bucket=self.bucket, prefix='../' + self.protected)
        self.post('/folder', 422, bucket=self.bucket, prefix='a' * 1024)

        folder = 'relatórios + 100%/'
        key = folder + 'contábil #1.txt'
        content = b'conferencia de bytes no MinIO'
        initial = self.post('/versioning', bucket=self.bucket).json()['status']
        self.assertEqual('Disabled', initial)
        self.post('/versioning-action', bucket=self.bucket, status='Enabled')
        self.assertEqual('Enabled', self.post('/versioning', bucket=self.bucket).json()['status'])
        self.post('/folder', bucket=self.bucket, prefix=folder)
        root = self.post('/objects', bucket=self.bucket).json()
        self.assertIn(folder, root['folders'])
        self.upload(key, content)
        self.assertEqual('minio_object_exists', self.upload(key, b'outro', 409)['code'])
        listing = self.post('/objects', bucket=self.bucket, prefix=folder).json()
        self.assertEqual(len(content), next(item for item in listing['objects'] if item['key'] == key)['size'])
        second_key = folder + 'segundo.txt'
        third_key = folder + 'terceiro.txt'
        self.upload(second_key, b'segundo')
        self.upload(third_key, b'terceiro')
        with patch('app.minio_manager.PAGE_SIZE', 2):
            cursor, seen = None, []
            for _ in range(3):
                page = self.post('/objects', bucket=self.bucket, prefix=folder, cursor=cursor).json()
                seen.extend(item['key'] for item in page['objects'])
                cursor = page['next_cursor']
                if not cursor:
                    break
            self.assertEqual({key, second_key, third_key}, set(seen) - {folder})
            self.assertEqual(len(set(seen)), len(seen))
        target = {'bucket': self.bucket, 'key': key}
        detail = self.post('/metadata', **target).json()
        self.assertEqual(len(content), detail['size'])
        download = self.post('/download', **target)
        self.assertEqual(content, download.content)
        self.assertIn('%23', download.headers['content-disposition'])
        self.post('/bucket-action', 409, bucket=self.bucket, action='delete', confirmation=self.bucket)
        self.post('/delete-object', 422, **target, confirmation='outra')
        self.post('/delete-object', **target, confirmation=key)
        versions = self.post('/versions', **target).json()['versions']
        marker = next(item for item in versions if item['deleted'])
        original = next(item for item in versions if not item['deleted'])
        self.assertEqual(content, self.post('/download', **target, version_id=original['version_id']).content)
        self.post('/delete-object', **target, confirmation=key, version_id=marker['version_id'])
        self.assertEqual(content, self.post('/download', **target).content)
        self.post('/delete-object', **target, confirmation=key, version_id=original['version_id'])
        for remove_key in (folder, second_key, third_key):
            for item in self.post('/versions', bucket=self.bucket, key=remove_key).json()['versions']:
                self.post('/delete-object', bucket=self.bucket, key=remove_key, confirmation=remove_key,
                          version_id=item['version_id'])
        self.post('/bucket-action', bucket=self.bucket, action='delete', confirmation=self.bucket)
        history = self.client.get(ROOT + '/history').json()['items']
        self.assertTrue(any(item['details']['operation'] == 'object_upload' for item in history))
        self.assertNotIn(self.credential['secret_key'], str(history))
        self.assertNotIn(key, str(history))


    def test_delegation_checks_the_bucket_on_list_and_direct_access(self):
        from app.core import cnpj_digits

        first = '110022330001'
        company = self.client.post('/api/companies', json={
            'name':'Empresa autorizada', 'code':'21', 'tax_id':first+cnpj_digits(first), 'regime':'outros',
        })
        self.assertEqual(201,company.status_code,company.text)
        cid = company.json()['id']
        self.post('/bucket-action', bucket=self.bucket, action='create')
        mapping = self.client.put(ROOT + '/company', json={'bucket':self.bucket, 'company_id':cid})
        self.assertEqual(200,mapping.status_code,mapping.text)
        self.assertEqual(201,self.client.post('/api/users',json={
            'username':'consulta','password':'Senha-consulta-123!','role':'viewer','company_ids':[cid],
            'tools_access':{'minio':{'scope':'companies'}},
        }).status_code)
        with TestClient(self.client.app) as delegated:
            login = delegated.post('/api/login',json={'username':'consulta','password':'Senha-consulta-123!'})
            self.assertEqual(200,login.status_code,login.text)
            delegated.headers['x-csrf-token'] = login.json()['csrf_token']
            self.assertEqual([self.bucket],[item['name'] for item in delegated.post(ROOT + '/buckets').json()['buckets']])
            self.assertEqual(200,delegated.post(ROOT + '/objects',json={'bucket':self.bucket}).status_code)
            self.assertEqual(403,delegated.post(ROOT + '/objects',json={'bucket':self.protected}).status_code)
            self.assertEqual(403,delegated.post(ROOT + '/bucket-action',json={
                'bucket':self.bucket,'action':'delete','confirmation':self.bucket,
            }).status_code)
        self.post('/bucket-action', bucket=self.bucket, action='delete', confirmation=self.bucket)


if __name__ == '__main__':
    unittest.main()
