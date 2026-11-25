"""Upstream console routes must honor the Escritura session."""
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import create_app
from app.vendor_consoles import PGADMIN, cookie_key, forwarded_headers, route_redirect, same_origin
from starlette.requests import Request


class VendorConsoleTests(unittest.TestCase):
    def test_sqlite_web_runs_same_origin_with_admin_only_access(self):
        with TemporaryDirectory() as data, patch.dict('os.environ', {'ESCRITURA_DATABASE_BACKEND': 'sqlite'}):
            with TestClient(create_app(data)) as client:
                root = '/ferramentas/sqlite/'
                self.assertEqual(401, client.get(root).status_code)
                signup = client.post('/api/setup', json={'username': 'gestor', 'password': 'Teste-gestor-1234!'})
                self.assertEqual(200, signup.status_code, signup.text)
                client.headers['x-csrf-token'] = signup.json()['csrf_token']
                session = client.get('/api/session').json()
                self.assertEqual({'sqlite': root}, session['vendor_tools'])
                page = client.get(root)
                self.assertEqual(200, page.status_code)
                self.assertIn('sqlite-web 0.8.2', page.text)
                self.assertIn('Voltar ao Escritura Integrada', page.text)
                self.assertEqual('DENY', page.headers['X-Frame-Options'])
                self.assertIn(root + 'static/', page.text)
                query = root + 'query/'
                self.assertEqual(403, client.post(query, data={'sql': 'SELECT 2'}).status_code)
                self.assertEqual(403, client.post(query, data={'sql': 'SELECT 2'},
                                                   headers={'origin': 'https://outra.example'}).status_code)
                result = client.post(query, data={'sql': "SELECT 'conferido-no-sqlite-web' AS abc"},
                                     headers={'origin': 'http://testserver'})
                self.assertEqual(200, result.status_code)
                self.assertRegex(result.text, r'<td>\s*conferido-no-sqlite-web\s*</td>')
                self.assertTrue(client.get(root + 'download/').content.startswith(b'SQLite format 3\0'))
                self.assertEqual(201, client.post('/api/users', json={
                    'username': 'consulta', 'role': 'viewer', 'password': 'Teste-consulta-1234!',
                }).status_code)
                self.assertEqual(200, client.post('/api/login', json={
                    'username': 'consulta', 'password': 'Teste-consulta-1234!',
                }).status_code)
                self.assertEqual({}, client.get('/api/session').json()['vendor_tools'])
                self.assertEqual(403, client.get(root).status_code)

    def test_proxy_replaces_identity_and_namespaces_vendor_cookies(self):
        scope = {'type': 'http', 'scheme': 'https', 'path': PGADMIN.path + '/',
                 'headers': [(b'host', b'escritura.example'), (b'cookie', b'escritura_session=token-exemplo'),
                             (b'x-escritura-user', b'fake'), (b'x-script-name', b'/redirect'),
                             (b'x-pgadmin-webserver-secret', b'fake')]}
        request = Request(scope)
        alias = cookie_key(request, PGADMIN, 'escritura_pgadmin')
        scope['headers'] = [(k,v) for k,v in scope['headers'] if k != b'cookie'] + [
            (b'cookie', f'escritura_session=token-exemplo; {alias}=sessao-pgadmin; token=outro'.encode())]
        request = Request(scope)
        headers = forwarded_headers(request, PGADMIN, {'user': {'id': 42}})
        self.assertEqual('usuario-42@admin.escritura.example.com', headers['x-escritura-user'])
        self.assertEqual(PGADMIN.path, headers['x-script-name'])
        self.assertNotEqual('fake', headers['x-pgadmin-webserver-secret'])
        self.assertEqual('escritura_pgadmin=sessao-pgadmin', headers['cookie'])
        self.assertEqual(PGADMIN.path + '/browser/', route_redirect('/browser/', request, PGADMIN))
        self.assertIsNone(route_redirect('https://fora.example/browser/', request, PGADMIN))

    def test_pgadmin_allows_browser_requests_after_external_https_termination(self):
        host = b'escritura.example'
        origin = b'https://' + host
        for source in ([(b'origin', origin)], [(b'referer', origin + PGADMIN.path.encode() + b'/browser/')]):
            with self.subTest(source=source):
                request = Request({'type': 'http', 'scheme': 'http', 'path': PGADMIN.path + '/browser/',
                                   'headers': [(b'host', host), (b'sec-fetch-site', b'same-origin'),
                                               (b'x-forwarded-proto', b'http'), *source]})
                self.assertTrue(same_origin(request))
                upstream = forwarded_headers(request, PGADMIN, {'user': {'id': 42}})
                self.assertEqual('https', upstream['x-scheme'])
                self.assertEqual('443', upstream['x-forwarded-port'])

        for site, supplied in ((b'cross-site', origin), (b'same-site', origin), (b'same-origin', b'null'),
                               (b'same-origin', b'https://fora.example'), (b'none', origin)):
            with self.subTest(site=site, supplied=supplied):
                request = Request({'type': 'http', 'scheme': 'http', 'path': PGADMIN.path + '/browser/',
                                   'headers': [(b'host', host), (b'sec-fetch-site', site), (b'origin', supplied),
                                               (b'x-forwarded-proto', b'https')]})
                self.assertFalse(same_origin(request))
