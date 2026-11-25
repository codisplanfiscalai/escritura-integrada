"""Fronteira HTTP e operações nativas em bases descartáveis."""
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api import create_app
from app.postgres_manager_transfer import tool

ROOT = '/api/postgres-manager'
DSN = os.environ.get('ESCRITURA_POSTGRES_TEST_DSN')


class ManagerAccessTests(unittest.TestCase):
    def test_status_requires_sysadmin_and_sqlite_does_not_load_driver(self):
        with TemporaryDirectory() as data, patch.dict(os.environ, {'ESCRITURA_DATABASE_BACKEND': 'sqlite'}):
            with TestClient(create_app(data)) as client:
                self.assertEqual(401, client.get(ROOT).status_code)
                setup = client.post('/api/setup', json={'username': 'gestor', 'password': 'Senha-Escritura-123!'})
                self.assertEqual(200, setup.status_code, setup.text)
                client.headers['x-csrf-token'] = setup.json()['csrf_token']
                self.assertFalse(client.get(ROOT).json()['available'])
                unavailable = client.post(ROOT + '/cluster', json={'username': 'operador', 'password': 'teste'})
                self.assertEqual(409, unavailable.status_code, unavailable.text)
                new_user = client.post('/api/users', json={
                    'username': 'consulta', 'password': 'Senha-consulta-123!', 'role': 'viewer',
                })
                self.assertEqual(201, new_user.status_code, new_user.text)
                login = client.post('/api/login', json={'username': 'consulta', 'password': 'Senha-consulta-123!'})
                self.assertEqual(200, login.status_code, login.text)
                client.headers['x-csrf-token'] = login.json()['csrf_token']
                self.assertEqual(403, client.get(ROOT).status_code)
                self.assertEqual(403, client.post(ROOT + '/query', json={
                    'username': 'operador', 'password': 'teste', 'database': 'teste', 'statement': 'SELECT 1',
                }).status_code)


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class PostgresManagerTests(unittest.TestCase):
    def test_catalog_management_protects_operational_schema_and_dependencies(self):
        import psycopg
        from psycopg.conninfo import make_conninfo

        self.post('/schema-action', 409, database=self.active, schema_name=self.schema, action='drop',
                  confirmation=self.schema)
        self.post('/database-action', action='create', database=self.active, name=self.target)
        schema = {'database': self.target, 'schema_name': 'Projetos do escritório'}
        self.post('/schema-action', **schema, action='create')
        with psycopg.connect(make_conninfo(DSN, dbname=self.target)) as conn:
            conn.execute('CREATE TABLE "Projetos do escritório".cadastro (id integer)')
        self.post('/schema-action', 400, **schema, action='drop', confirmation=schema['schema_name'])
        table = next(item for item in self.post('/objects', **schema)['items'] if item['name'] == 'cadastro')
        relation = schema | {'oid': table['oid'], 'kind': 'table'}
        self.post('/relation-action', **relation, action='rename', new_name='Cadastro fiscal')
        self.post('/relation-action', 422, **relation, action='drop', confirmation='cadastro')
        self.post('/relation-action', **relation, action='drop', confirmation='Cadastro fiscal')
        self.post('/schema-action', **schema, action='rename', new_name='Projetos')
        self.post('/schema-action', database=self.target, schema_name='Projetos', action='drop', confirmation='Projetos')

    def test_full_csv_export_and_transactional_import(self):
        import psycopg
        from psycopg.conninfo import make_conninfo

        self.post('/database-action', action='create', database=self.active, name=self.target)
        dsn = make_conninfo(DSN, dbname=self.target)
        with psycopg.connect(dsn) as conn:
            conn.execute("CREATE TABLE public.fixture (id integer PRIMARY KEY, name text)")
        items = self.post('/objects', database=self.target, schema_name='public')['items']
        table = next(item for item in items if item['name'] == 'fixture')
        target = {'database': self.target, 'schema_name': 'public', 'oid': table['oid'], 'kind': 'table'}

        def upload(content, expected):
            response = self.client.post(ROOT + '/import-csv', data=target, files={'file': ('fixture.csv', content)})
            self.assertEqual(expected, response.status_code, response.text)
            return response

        self.assertEqual({'rows': 1}, upload('id,name\n1,Escritório\n'.encode(), 200).json())
        upload(b'id,name\n2,nao-gravar\n1,duplicado\n', 400)
        exported = self.client.post(ROOT + '/export-csv', json=target)
        self.assertEqual(200, exported.status_code, exported.text)
        self.assertEqual('id,name\n1,Escritório\n', exported.content.decode())

    def test_native_backup_and_restore_to_a_new_database(self):
        import psycopg
        from psycopg.conninfo import make_conninfo

        dump_tool = tool('pg_dump')
        if not dump_tool or not tool('pg_restore') or b' 17.' not in subprocess.check_output([dump_tool, '--version']):
            self.skipTest('Requires PostgreSQL 17 native clients')
        self.post('/database-action', action='create', database=self.active, name=self.target)
        with psycopg.connect(make_conninfo(DSN, dbname=self.target)) as conn:
            conn.execute("CREATE TABLE public.fixture (id integer PRIMARY KEY, name text)")
            conn.execute("INSERT INTO public.fixture VALUES (1, 'Dados da base de origem')")
        backup = self.client.get(ROOT + '/backup', params={'database': self.target})
        self.assertEqual(200, backup.status_code, backup.text if not backup.is_success else '')
        self.assertTrue(backup.content.startswith(b'PGDMP'))
        restore = self.client.post(ROOT + '/restore', data={'database': self.renamed},
                                   files={'file': ('fixture.dump', backup.content)})
        self.assertEqual(200, restore.status_code, restore.text)
        with psycopg.connect(make_conninfo(DSN, dbname=self.renamed)) as conn:
            self.assertEqual((1, 'Dados da base de origem'), conn.execute('SELECT * FROM public.fixture').fetchone())
        duplicate = self.client.post(ROOT + '/restore', data={'database': self.target},
                                     files={'file': ('fixture.dump', backup.content)})
        self.assertEqual(409, duplicate.status_code, duplicate.text)

    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict
        from app.postgres_operational import OperationalDatabase, PostgresSettings

        suffix = uuid4().hex[:16]
        self.active = conninfo_to_dict(DSN)['dbname']
        self.operator = 'gestor_' + suffix
        self.schema = 'escritura_' + suffix
        self.target = 'base_' + suffix
        self.renamed = self.target + '_nova'
        self.role_secret = uuid4().hex
        self.addCleanup(self.drop_fixture)
        self.tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            'ESCRITURA_DATABASE_BACKEND': 'postgresql', 'ESCRITURA_DATABASE_URL': DSN,
            'ESCRITURA_DATABASE_SCHEMA': self.schema,
            'ESCRITURA_POSTGRES_MANAGER_USER': self.operator,
            'ESCRITURA_POSTGRES_MANAGER_PASSWORD': self.role_secret,
        }))
        with psycopg.connect(DSN, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
            conn.execute(sql.SQL('CREATE ROLE {} LOGIN CREATEDB PASSWORD {}').format(
                sql.Identifier(self.operator), sql.Literal(self.role_secret)))
        OperationalDatabase(PostgresSettings(DSN, schema=self.schema), self.tmp, initialize=True)
        self.client = self.enterContext(TestClient(create_app(self.tmp)))
        setup = self.client.post('/api/setup', json={'username': 'gestor', 'password': 'Senha-Escritura-123!'})
        self.assertEqual(200, setup.status_code, setup.text)
        self.client.headers['x-csrf-token'] = setup.json()['csrf_token']

    def drop_fixture(self):
        import psycopg
        from psycopg import sql

        with psycopg.connect(DSN, autocommit=True) as conn:
            for database in (self.target, self.renamed):
                conn.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(database)))
            conn.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(self.schema)))
            conn.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(self.operator)))

    def post(self, path, expected=200, **body):
        response = self.client.post(ROOT + path, json=body)
        self.assertEqual(expected, response.status_code, response.text)
        return response.json()

    def query(self, statement, *, mode='read', limit=200, expected=200):
        return self.post('/query', expected, database=self.target, statement=statement, mode=mode, limit=limit)

    def test_create_browse_edit_query_audit_and_drop_database(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        self.assertEqual(self.active, self.client.get(ROOT).json()['active_database'])
        cluster = self.post('/cluster')
        self.assertTrue(cluster['role']['create_database'])
        self.assertIn(self.active, [item['name'] for item in cluster['databases']])

        self.post('/database-action', database=self.active, action='create', name=self.target)
        with psycopg.connect(make_conninfo(DSN, dbname=self.target), autocommit=True) as conn:
            conn.execute(sql.SQL('GRANT CREATE ON DATABASE {} TO {}').format(sql.Identifier(self.target),
                                                                              sql.Identifier(self.operator)))
            conn.execute(sql.SQL('GRANT CREATE ON SCHEMA public TO {}').format(sql.Identifier(self.operator)))
        metadata = self.post('/database', database=self.target)
        self.assertIn('public', [item['name'] for item in metadata['schemas']])
        self.query('CREATE TABLE "Amostra de dados" (id int PRIMARY KEY, nome text, observacao text)', mode='write')
        self.query('INSERT INTO "Amostra de dados" VALUES (2, $$Turno; noite$$, NULL), (1, $$Ação$$, $$Z$$)', mode='write')
        self.assertEqual('CREATE VIEW', self.query(
            'CREATE VIEW painel AS SELECT id FROM "Amostra de dados"', mode='write')['command'])
        self.query('CREATE SCHEMA controle', mode='write')
        items = self.post('/objects', database=self.target, schema_name='public')['items']
        table = next(item for item in items if item['kind'] == 'table')
        target = {'database': self.target, 'schema_name': 'public', 'oid': table['oid'], 'kind': table['kind']}
        self.assertEqual(['id', 'nome', 'observacao'], [c['name'] for c in self.post('/detail', **target)['columns']])
        page1 = self.post('/data', **target, limit=1)
        self.assertTrue(page1['more'])
        self.assertEqual([['1', 'Ação', 'Z']], page1['rows'])
        self.assertEqual([['2', 'Turno; noite', None]], self.post('/data', **target, limit=1, page=2)['rows'])
        first = {'key': {'id': '1'}, 'version': page1['row_versions'][0]}
        self.assertEqual(1, self.post('/row', **target, action='update', values={'observacao': None}, **first)['affected'])
        self.assertEqual('pg_row_changed', self.post('/row', 409, **target, action='delete', **first)['code'])
        self.assertEqual(1, self.post('/row', **target, action='insert', values={'id': '3', 'nome': 'Grade'})['affected'])
        page3 = self.post('/data', **target, limit=1, page=3)
        self.assertEqual([['3', 'Grade', None]], page3['rows'])
        self.assertEqual(1, self.post('/row', **target, action='delete', key={'id': '3'},
                                      version=page3['row_versions'][0])['affected'])
        self.assertEqual('pg_object_missing', self.post('/detail', 404, **(target | {'schema_name': 'outro'}))['code'])

        self.assertEqual('25006', self.query('UPDATE "Amostra de dados" SET nome = $$X$$', expected=400)['code'])
        self.assertEqual('42601', self.query('SELECT 1; SELECT 2;', expected=400)['code'])
        update = self.query('UPDATE "Amostra de dados" SET nome=$$Atualizado$$ WHERE id=1 RETURNING nome', mode='write')
        self.assertEqual([['Atualizado']], update['rows'])
        self.assertEqual('UPDATE 1', update['command'])
        limited = self.query('SELECT id FROM "Amostra de dados" ORDER BY id', limit=1)
        self.assertTrue(limited['truncated'])
        self.assertEqual([['1']], limited['rows'])
        self.assertEqual(['v'], self.query('SELECT NULL AS v WHERE false')['columns'])
        self.assertEqual('pg_copy', self.query('COPY "Amostra de dados" TO STDOUT', expected=422)['code'])
        self.assertEqual('VACUUM', self.query('VACUUM (ANALYZE) "Amostra de dados"', mode='maintenance')['command'])
        self.assertIn(self.operator, [item['name'] for item in self.post('/server')['roles']])

        history = self.client.get(ROOT + '/history').json()['items']
        self.assertTrue(any(item['details'].get('sql_sha256') for item in history))
        self.assertNotIn('Atualizado', str(history))
        self.assertNotIn(self.role_secret, str(history))
        self.post('/database-action', 409, database=self.active, action='drop', name=self.active, confirmation=self.active)
        self.post('/database-action', database=self.target, action='rename', name=self.renamed)
        self.post('/database-action', 422, database=self.renamed, action='drop', name=self.renamed)
        self.post('/database-action', database=self.renamed, action='drop', name=self.renamed, confirmation=self.renamed)

    def test_requires_csrf_scram_and_a_nonprivileged_postgres_role(self):
        import psycopg
        from psycopg import sql

        response = self.client.post(ROOT + '/cluster', headers={'x-csrf-token': ''},
                                    json={'username': self.operator, 'password': self.role_secret})
        self.assertEqual('invalid_csrf', response.json()['code'])
        with psycopg.connect(DSN, autocommit=True) as conn:
            conn.execute(sql.SQL('GRANT pg_read_server_files TO {}').format(sql.Identifier(self.operator)))
        self.assertEqual('pg_sql_role_required', self.post('/query', 409, database=self.active, statement='SELECT 1')['code'])

    def test_superuser_deploy_opens_sql_and_restores_without_editor_credentials(self):
        import psycopg
        from psycopg.conninfo import make_conninfo

        os.environ.pop('ESCRITURA_POSTGRES_MANAGER_USER')
        os.environ.pop('ESCRITURA_POSTGRES_MANAGER_PASSWORD')
        with TestClient(create_app(self.tmp)) as client:
            session = client.post('/api/login', json={'username': 'gestor', 'password': 'Senha-Escritura-123!'})
            self.assertEqual(200, session.status_code, session.text)
            client.headers['x-csrf-token'] = session.json()['csrf_token']
            self.assertTrue(client.post(ROOT + '/cluster', json={}).json()['sql_available'])
            active = {'database': self.active, 'schema_name': self.schema}
            role = client.post(ROOT + '/query', json=active | {'statement': """
                SELECT r.rolname, r.rolsuper, r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                       pg_has_role(r.oid, 'pg_execute_server_program', 'MEMBER')
                FROM pg_roles r WHERE r.rolname = current_user
            """})
            self.assertEqual(200, role.status_code, role.text)
            username, *privileges = role.json()['rows'][0]
            self.assertTrue(username.startswith('escritura_sql_'))
            self.assertEqual(['f'] * 5, privileges)
            self.assertEqual(403, client.post(ROOT + '/query', json=active |
                {'statement':'SELECT count(*) FROM pg_catalog.pg_authid'}).status_code)
            companies = client.post(ROOT + '/query', json=active | {'statement':'SELECT count(*) FROM companies'})
            self.assertEqual(200, companies.status_code, companies.text)
            self.assertEqual(200, client.post(ROOT + '/database-action', json={
                'database':self.active, 'action':'create', 'name':self.target,
            }).status_code)
            target = {'database':self.target, 'schema_name':'public', 'mode':'write'}
            for statement in ('CREATE TABLE demonstracao (id integer PRIMARY KEY)',
                              'INSERT INTO demonstracao VALUES (1)'):
                result = client.post(ROOT + '/query', json=target | {'statement':statement})
                self.assertEqual(200, result.status_code, result.text)
            report = client.get(ROOT + '/history').json()['items']
            self.assertTrue(any(item['details'].get('postgres_role') == username for item in report))

            if tool('pg_dump') and tool('pg_restore') and b' 17.' in subprocess.check_output([tool('pg_dump'), '--version']):
                dump = client.get(ROOT + '/backup', params={'database':self.target})
                self.assertEqual(200, dump.status_code)
                restore = client.post(ROOT + '/restore', data={'database':self.renamed},
                                      files={'file':('fixture.dump',dump.content)})
                self.assertEqual(200, restore.status_code, restore.text)
                with psycopg.connect(make_conninfo(DSN, dbname=self.renamed)) as conn:
                    self.assertEqual((1,), conn.execute('SELECT * FROM public.demonstracao').fetchone())


    def test_assigned_bases_are_enforced_by_the_server(self):
        from app.core import cnpj_digits

        def company(code):
            first = code.zfill(8) + '0001'
            result = self.client.post('/api/companies', json={'name': 'Empresa ' + code, 'code': code,
                                      'tax_id':first + cnpj_digits(first), 'regime':'outros'})
            self.assertEqual(201,result.status_code,result.text)
            return result.json()['id']

        first, second = company('31'), company('32')
        self.post('/database-action', database=self.active, action='create', name=self.target)
        self.post('/database-action', database=self.active, action='create', name=self.renamed)
        for name, cid in ((self.target, first), (self.renamed, second)):
            reply = self.client.put(ROOT + '/company', json={'database':name, 'company_id':cid})
            self.assertEqual(200, reply.status_code, reply.text)
        self.assertEqual(201, self.client.post('/api/users', json={
            'username':'consulta', 'role':'viewer', 'password':'Senha-consulta-123!', 'company_ids':[first],
            'tools_access':{'postgres':{'scope':'companies'}},
        }).status_code)
        user = self.enterContext(TestClient(self.client.app))
        reply = user.post('/api/login', json={'username':'consulta', 'password':'Senha-consulta-123!'})
        self.assertEqual(200, reply.status_code, reply.text)
        user.headers['x-csrf-token'] = reply.json()['csrf_token']
        self.assertEqual(['postgres'], user.get('/api/session').json()['tools'])
        visible = user.post(ROOT + '/cluster').json()['databases']
        self.assertEqual([self.target], [item['name'] for item in visible])
        self.assertEqual(200, user.post(ROOT + '/database', json={'database':self.target}).status_code)
        self.assertEqual(403, user.post(ROOT + '/database', json={'database':self.renamed}).status_code)
        self.assertEqual(403, user.post(ROOT + '/query', json={'database':self.target,'statement':'SELECT 1'}).status_code)
        self.assertEqual(403, user.post(ROOT + '/objects', json={'database':self.target,'schema_name':'pg_catalog'}).status_code)


if __name__ == '__main__':
    unittest.main()
