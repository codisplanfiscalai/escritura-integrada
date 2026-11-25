"""Regression coverage for backend-aware navigation and admin-only local tools."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import create_app
from app.tool_access import workspace_tools


class BackendToolsTests(unittest.TestCase):
    def test_tools_follow_actual_backends_and_role(self):
        grants = {'postgres': {'scope':'all'}, 'minio': {'scope':'all'}}
        with patch.dict('os.environ', {'ESCRITURA_MINIO_ENDPOINT':'http://minio:9000',
                                        'ESCRITURA_PGADMIN_URL':'https://dados.example.org/pgadmin/'}):
            self.assertEqual((['sqlite', 'local-files'], None),
                             workspace_tools(SimpleNamespace(backend='sqlite'),False,True,grants))
            self.assertEqual((['postgres','minio'], 'https://dados.example.org/pgadmin/'),
                             workspace_tools(SimpleNamespace(backend='postgresql'),False,True,grants))
            self.assertEqual((['postgres','minio'], None),
                             workspace_tools(SimpleNamespace(backend='postgresql'),False,False,grants))
            self.assertEqual(([], None), workspace_tools(SimpleNamespace(backend='sqlite'),False,False,grants))
        with patch.dict('os.environ', {'ESCRITURA_MINIO_ENDPOINT':'','ESCRITURA_PGADMIN_URL':'https://user:password@host/'}):
            self.assertEqual((['postgres','local-files'], None),
                             workspace_tools(SimpleNamespace(backend='postgresql'),False,True,grants))

    def test_sqlite_query_backup_local_files_and_admin_boundary(self):
        with TemporaryDirectory() as target, patch.dict('os.environ', {'ESCRITURA_DATABASE_BACKEND':'sqlite'}):
            with TestClient(create_app(target)) as client:
                self.assertEqual(401, client.get('/api/sqlite-manager/catalog').status_code)
                setup = client.post('/api/setup',json={'username':'gestor','password':'Teste-gestor-1234!'})
                self.assertEqual(200,setup.status_code,setup.text)
                client.headers['x-csrf-token'] = setup.json()['csrf_token']
                self.assertEqual(['sqlite', 'local-files'], client.get('/api/session').json()['tools'])
                catalog = client.get('/api/sqlite-manager/catalog')
                self.assertEqual(200,catalog.status_code,catalog.text)
                self.assertIn('companies',[item['name'] for item in catalog.json()['objects']])
                self.assertEqual([[2]], client.post('/api/sqlite-manager/query',json={'sql':'select 2'}).json()['rows'])
                for sql in ("ATTACH DATABASE ':memory:' AS test", "PRAGMA writable_schema=ON",
                            "SELECT load_extension('test')", "DELETE FROM sessions"):
                    r = client.post('/api/sqlite-manager/query', json={
                        'sql':sql,'write':True,'confirmation':'escritura.sqlite3'})
                    self.assertEqual(422,r.status_code,r.text)
                self.assertEqual({'messages':['ok']},client.get('/api/sqlite-manager/integrity').json())
                copy = client.get('/api/sqlite-manager/backup')
                self.assertEqual(200,copy.status_code)
                backup_path = Path(target)/'test-copy.db'
                backup_path.write_bytes(copy.content)
                with sqlite3.connect(backup_path) as saved:
                    self.assertEqual('ok',saved.execute('PRAGMA quick_check').fetchone()[0])
                root = '/api/local-storage-manager'
                self.assertEqual(200,client.post(root+'/folder',json={'path':'','name':'Pasta fiscal'}).status_code)
                upload = client.post(root+'/file',data={'path':'Pasta fiscal'},files={'file':('relatorio.txt',b'abc')})
                self.assertEqual(200,upload.status_code,upload.text)
                self.assertEqual(b'abc', client.get(root+'/file',params={'path':'Pasta fiscal/relatorio.txt'}).content)
                for path in ('../escritura.sqlite3','a/../../dados','C:\\Windows'):
                    self.assertEqual(422,client.get(root+'/file',params={'path':path}).status_code)
                self.assertEqual(409,client.delete(root+'/file',params={'path':'Pasta fiscal'}).status_code)
                self.assertEqual(200,client.delete(root+'/file',params={'path':'Pasta fiscal/relatorio.txt'}).status_code)
                self.assertEqual(200,client.delete(root+'/file',params={'path':'Pasta fiscal'}).status_code)
                self.assertEqual(201,client.post('/api/users',json={'username':'consulta','password':'Teste-usuario-1234!','role':'viewer'}).status_code)
                login = client.post('/api/login',json={'username':'consulta','password':'Teste-usuario-1234!'})
                self.assertEqual(200,login.status_code,login.text)
                self.assertEqual([],client.get('/api/session').json()['tools'])
                self.assertEqual(403,client.get('/api/sqlite-manager/catalog').status_code)
                self.assertEqual(403,client.get(root+'/documents').status_code)
                self.assertEqual(403,client.get('/api/minio-admin/overview').status_code)
