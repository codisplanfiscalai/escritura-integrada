"""Ativação da CBS, com o emissor OAuth e o armazenamento de retornos simulados."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import assisted_sync
from app.assisted_credentials import API_URLS, TOKEN_URL, read_secret, row
from app.assisted_store import BETA, PILOT
from app.core import DomainError
import test_core as fixtures
from tests.test_postgres_operational import PostgresFixture


class ActivationTests(unittest.TestCase):
    create_company = fixtures.CoreApiTests.create_company
    activate = fixtures.CoreApiTests.activate
    scope = fixtures.CoreApiTests.scope
    tearDown = fixtures.CoreApiTests.tearDown

    def setUp(self):
        fixtures.CoreApiTests.setUp(self)
        self.company = self.create_company("CBS001", "123456780001")
        self.cid = self.company["id"]
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, ESCRITURA_RECEPTION_VAULT_DIR=directory))
        self.enable = self.scope('/assisted/cbs/enable', self.cid)
        self.settings = self.scope('/assisted/settings', self.cid)
        self.keys = dict(client_id='id-ficticio', client_secret='segredo-ficticio')

    def start(self, **body):
        return self.client.post(self.enable, params={'env':BETA}, json={'version':0, **body})

    def test_activation_from_company_registration_schedules_and_reuses_the_vault(self):
        self.assertNotEqual(self.cid, self.client.get('/api/session').json()['active_company_id'])
        self.assertEqual(self.company['tax_id'], self.client.get(self.settings,params={'env':BETA}).json()['consumer'])
        with patch('app.assisted_sync.fetch', return_value={'access_token':'token-ficticio'}) as remote:
            activated = self.start(**self.keys)
            self.assertEqual(200, activated.status_code, activated.text)
            data = activated.json()
            self.assertEqual((True,24,1,'receita',API_URLS[BETA]), (
                data['configured'],data['interval'],data['version'],data['download_mode'],data['api_url']))
            self.assertEqual(TOKEN_URL, remote.call_args.args[0])
            self.assertEqual(b'grant_type=client_credentials',remote.call_args.args[2])
            self.assertEqual(data,self.start(**self.keys).json())
            self.assertEqual(1,remote.call_count)
            assisted_sync.schedule(self.core.db)
            assisted_sync.schedule(self.core.db)
            with self.core.db.read() as c:
                jobs = c.execute('SELECT company_id,kind,state FROM rtc_requests ORDER BY kind').fetchall()
                self.assertEqual([(self.cid,'credito','fila'),(self.cid,'debito','fila')],[tuple(j[k] for k in ('company_id','kind','state')) for j in jobs])
                stored = row(c,self.cid,BETA)
                self.assertNotIn(b'segredo-ficticio',bytes(stored['secret']))
                self.assertNotIn('access_token',read_secret(self.core.db,c,stored))
            for secret in (*self.keys.values(),'token-ficticio'):
                self.assertNotIn(secret,activated.text)
            paused = self.client.put(self.settings,params={'env':BETA},json={**data,'interval':0}).json()
            self.assertEqual(0,paused['interval'])
            self.assertEqual(24,self.start(version=paused['version']).json()['interval'])
            self.assertEqual(2,remote.call_count)
        self.assertFalse(self.client.get(self.settings,params={'env':PILOT}).json()['configured'])

    def test_fresh_setup_procurator_errors_and_credential_rotation_race(self):
        with patch('app.assisted_sync.fetch',side_effect=DomainError('recusada',502,'remote_401')) as remote:
            self.assertEqual(422,self.start().status_code)
            self.assertEqual(422,self.start(client_secret='incompleta').status_code)
            self.assertEqual(422,self.start(api_url='invalida',**self.keys).status_code)
            remote.assert_not_called()
            self.assertEqual('cbs_credentials_rejected',self.start(**self.keys).json()['code'])
            self.assertFalse(self.client.get(self.settings,params={'env':BETA}).json()['configured'])
        def rotate_before_commit(*args):
            updated = self.client.put(self.settings,params={'env':BETA},json={
                **self.keys,'version':0,'interval':0,'consumer':'12345678901','download_hosts':['cofre.example']})
            self.assertEqual(200,updated.status_code,updated.text)
            return {'access_token':'temporario'}
        with patch('app.assisted_sync.fetch',side_effect=rotate_before_commit):
            self.assertEqual(409,self.start(**self.keys).status_code)
        with patch('app.assisted_sync.fetch',return_value={'access_token':'temporario'}):
            data=self.start(version=1).json()
            self.assertEqual((24,'12345678901',['cofre.example']),(data['interval'],data['consumer'],data['download_hosts']))
            pilot=self.client.post(self.enable,params={'env':PILOT},json={
                **self.keys,'consumer':'123.456.789-01','version':0})
            self.assertEqual(200,pilot.status_code,pilot.text)
            self.assertEqual((API_URLS[PILOT],'12345678901'),(pilot.json()['api_url'],pilot.json()['consumer']))

    def test_file_profile_is_reused_and_permissions_precede_authentication(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,ESCRITURA_CBS_CREDENTIALS=root):
            file=Path(root)/(self.company['tax_id'][:8]+'-'+BETA+'.json')
            file.write_text(json.dumps({**self.keys,'consumer':'12345678901','download_hosts':['cofre.example']}))
            file.chmod(0o600)
            u=self.client.post('/api/users',json={'username':'cadastro','password':'Senha-ficticia-123!',
                'role':'custom','company_ids':[self.cid],'permissions':[{'company_id':self.cid,
                'routine':'system.companies','action':a,'effect':'allow'} for a in ('read','edit')]})
            self.assertIn(u.status_code,(200,201))
            viewer = TestClient(self.app)
            self.addCleanup(viewer.close)
            with patch('app.assisted_sync.fetch',return_value={'access_token':'teste'}) as remote:
                login=viewer.post('/api/login',json={'username':'cadastro','password':'Senha-ficticia-123!'})
                viewer.headers['X-CSRF-Token']=login.json()['csrf_token']
                self.assertFalse(viewer.get(self.settings,params={'env':BETA}).json()['can_enable'])
                self.assertEqual(403,viewer.post(self.enable,params={'env':BETA},json={'version':0}).status_code)
                self.assertEqual(403,self.client.post(self.enable,params={'env':BETA},json={'version':0},
                    headers={'X-CSRF-Token':''}).status_code)
                remote.assert_not_called()
                enabled=self.start()
                self.assertEqual(200,enabled.status_code,enabled.text)
                self.assertEqual(['cofre.example'],enabled.json()['download_hosts'])
                remote.assert_called_once()


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'), 'Exige PostgreSQL de testes.')
class PostgresActivationTests(PostgresFixture,ActivationTests):
    pass


class SignedReturnTests(unittest.TestCase):
    def test_public_signed_link_pins_https_and_keeps_the_original_query(self):
        profile={'download_mode':'receita','download_hosts':[]}
        url='https://arquivos.exemplo.test/pasta/arquivo?assinatura=a%2Fb&campo=2'
        with (patch('app.integrations.public_addresses',return_value=['192.0.2.1']) as resolve,
              patch('app.assisted_sync.socket.create_connection') as network,
              patch('app.assisted_sync.ssl.create_default_context') as tls,
              patch('app.assisted_sync.http.client.HTTPSConnection') as connection):
            response=connection.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b'{"exemplo":true}'
            self.assertEqual(response.read.return_value,assisted_sync.download_signed(url,profile))
            resolve.assert_called_once_with('arquivos.exemplo.test')
            network.assert_called_once_with(('192.0.2.1',443),timeout=25)
            self.assertEqual('arquivos.exemplo.test',tls.return_value.wrap_socket.call_args.kwargs['server_hostname'])
            connection.return_value.request.assert_called_once_with('GET','/pasta/arquivo?assinatura=a%2Fb&campo=2')
            response.status=302
            with self.assertRaises(DomainError):
                assisted_sync.download_signed(url,profile)
        with (patch('app.integrations.public_addresses',side_effect=ValueError()) as resolve,
              patch('app.assisted_sync.socket.create_connection') as network):
            with self.assertRaises(DomainError):
                assisted_sync.download_signed(url,profile)
            network.assert_not_called()
        with self.assertRaises(DomainError):
            assisted_sync.download_signed(url,{'download_hosts':['outro.exemplo.test']})
