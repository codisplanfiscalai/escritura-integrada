"""Conferência da cadeia de entrega com instaladores sintéticos."""
from hashlib import sha256
import base64
from io import BytesIO
from zipfile import ZipFile
from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app import installers
from app.api import create_app
from app.minio_manager import BucketAction, MinioManager, Object, Versioning
from app.installer_retention import Copy, artifact, inventory, plan
from scripts.ci.stage_downloads import prepare, SYNC


def fixture(root):
    source = root / 'artifacts'
    for label, (_, extension) in SYNC.items():
        folder = source / ('Escritura-Sync-' + label)
        folder.mkdir(parents=True)
        payload = label.encode()
        name = 'Escritura Sync_0.5.0_x64-setup.exe' if label == 'Windows-x64' else 'setup' + extension
        (folder / name).write_bytes(payload)
        (folder / 'SHA256SUMS.txt').write_text(sha256(payload).hexdigest() + '  ' + name + '\n')
    prefix = 'EscrituraIntegrada-0.9.1-dev.12'
    for folder, suffix in (
        ('windows-dist', '-windows-x64-setup.exe'), ('windows-dist', '-windows-x64.zip'),
        ('macos-arm64-dist', '-macos-arm64.pkg'), ('macos-x64-dist', '-macos-x64.pkg'),
    ):
        (source / folder).mkdir(exist_ok=True)
        (source / folder / (prefix + suffix)).write_bytes(suffix.encode())
    return source


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = fixture(self.root)
        self.bundle = self.root / 'installers'
        self.enterContext(patch.object(installers, 'BUNDLE', self.bundle))
        self.enterContext(patch.dict(os.environ, {
            'ESCRITURA_DATABASE_BACKEND': 'sqlite', 'ESCRITURA_MINIO_ENDPOINT': '',
        }))

    def test_packaged_catalog_and_authenticated_download(self):
        prepare(self.source, self.bundle, '0.5.0')
        with TestClient(create_app(str(self.root / 'data'))) as client:
            rows = installers.catalog()
            expected = {f'EscrituraSync-0.5.0-{platform}{extension}' for platform, extension in SYNC.values()}
            self.assertEqual({row['product'] for row in rows}, {'sync'})
            self.assertEqual({row['name'] for row in rows}, expected)
            self.assertEqual({file.name for file in self.bundle.iterdir()}, expected | {'index.json'})
            row = next(row for row in rows if row['platform'] == 'windows-x64')
            self.assertEqual(client.get('/api/downloads').status_code, 401)
            url = '/api/downloads/' + row['name']
            self.assertEqual(client.get(url).status_code, 401)
            login = client.post('/api/setup', json={'username': 'operador', 'password': 'Acesso-Teste-123!'})
            self.assertEqual(login.status_code, 200, login.text)
            self.assertEqual(client.get('/api/downloads').json()['files'], rows)
            response = client.get(url)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(sha256(response.content).hexdigest(), row['sha256'])
            self.assertIn('attachment;', response.headers['content-disposition'])
            self.assertEqual(client.get('/api/downloads/EscrituraIntegrada-0.9.1-dev.12-windows-x64.zip').status_code, 404)

    def test_monitor_origin_package_and_signed_update(self):
        folder = self.source / 'Escriture-Monitor-Windows-x64'
        folder.mkdir()
        raw = b'instalador de teste'
        (folder / 'Escriture-Monitor-Windows-x64.exe').write_bytes(raw)
        prepare(self.source, self.bundle, '0.5.0', monitor=True)
        origin = 'https://escriture.exemplo.test:9443'
        with TestClient(create_app(str(self.root / 'data')), base_url=origin) as client:
            url = '/api/downloads/monitor/package/windows-x64'
            self.assertEqual(client.get(url, params={'origin': origin}).status_code, 401)
            self.assertEqual(client.post('/api/setup', json={'username':'operador','password':'Acesso-Teste-123!'}).status_code, 200)
            for invalid in ('https://outro.test', 'http://escriture.exemplo.test:9443', 'https://['):
                self.assertEqual(client.get(url, params={'origin': invalid}).status_code, 422)
            response = client.get(url, params={'origin': origin, 'sha256': sha256(raw).hexdigest()})
            self.assertEqual(response.status_code, 200, response.text[:120] if response.status_code != 200 else '')
            with ZipFile(BytesIO(response.content)) as archive:
                self.assertEqual(archive.read('Escriture-Monitor-Setup.exe'), raw)
                sidecar = json.loads(archive.read('escriture-monitor.json'))
                self.assertEqual(sidecar['origin'], origin)
            client.cookies.clear()
            feed = '/distribution/monitor/windows-x64/'
            envelope = client.get(feed + 'manifest').json()
            self.assertEqual(sidecar['public_key'], envelope['public_key'])
            key = ECC.import_key(base64.b64decode(envelope['public_key']))
            DSS.new(key, 'fips-186-3', encoding='der').verify(SHA256.new(envelope['manifest'].encode()),
                                                            base64.b64decode(envelope['signature']))
            row = json.loads(envelope['manifest'])
            self.assertEqual(row['sha256'], sha256(raw).hexdigest())
            self.assertEqual(client.get(feed + 'packages/' + row['sha256']).content, raw)
            self.assertEqual(client.get(feed + 'packages/' + '0' * 64).status_code, 404)

    @unittest.skipUnless(sys.platform == 'linux' and shutil.which('docker'), 'Requer Docker Linux')
    def test_docker_context_contains_catalog_and_verified_installers(self):
        context = self.root / 'context'
        downloads = context / 'app/data/downloads'
        monitor = self.source / 'Escriture-Monitor-Windows-x64'
        monitor.mkdir()
        (monitor / 'Escriture-Monitor-Windows-x64.exe').write_bytes(b'monitor')
        prepare(self.source, downloads, '0.5.0', monitor=True)
        (downloads / 'outro.exe').write_bytes(b'fora do pacote')
        shutil.copyfile(Path(__file__).resolve().parents[1] / '.dockerignore', context / '.dockerignore')
        exported = self.root / 'exported'
        subprocess.run(
            ['docker', 'buildx', 'build', '--network=none', '--file', '-',
             '--output', f'type=local,dest={exported}', str(context)],
            input='FROM scratch\nCOPY app/ /app/\n', text=True, check=True, timeout=120,
        )
        copied = exported / 'app/data/downloads'
        rows = installers.catalog(copied)
        self.assertEqual(rows, installers.catalog(downloads))
        self.assertEqual({path.name for path in copied.iterdir()}, {'index.json', *(row['name'] for row in rows)})
        for row in rows:
            self.assertEqual(sha256((copied / row['name']).read_bytes()).hexdigest(), row['sha256'])

    def test_sync_windows_asset_from_a_different_version_aborts_staging(self):
        with self.assertRaisesRegex(ValueError, 'não corresponde à versão 0.6.0'):
            prepare(self.source, self.bundle, '0.6.0')
        self.assertEqual(installers.catalog(), [])

    def test_sync_artifact_with_wrong_hash_aborts_staging(self):
        installer = next((self.source / 'Escritura-Sync-Windows-x64').glob('*.exe'))
        installer.write_bytes(b'arquivo alterado')
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            prepare(self.source, self.bundle, '0.5.0')
        self.assertEqual(installers.catalog(), [])

    def synthetic_bundle(self, version, raw):
        name = f'EscrituraSync-{version}-windows-x64.exe'
        self.bundle.mkdir(exist_ok=True)
        (self.bundle / name).write_bytes(raw)
        row = dict(product='sync',name=name,version=version,platform='windows-x64',
                   sha256=sha256(raw).hexdigest(),size=len(raw))
        (self.bundle / 'index.json').write_text(json.dumps([row]))
        return row

    def test_plan_never_deletes_on_empty_partial_or_rolled_back_publication(self):
        def obj(version, data):
            row = self.synthetic_bundle(version,data)
            key = installers.target_for(type('Store',(),{'protected_bucket':'fixture'}),row).key
            return Copy(key,None,True,'',row)
        copies = [obj(v,v.encode()) for v in ('0.5.0','0.6.2','0.6.10','0.6.11-dev.2','0.6.11-dev.10')]
        active = copies[-1].row
        retained,obsolete,report = plan(copies,[active])
        self.assertTrue(report['ready'])
        self.assertEqual({'0.6.11-dev.10','0.6.11-dev.2'},{c.row['version'] for c in retained})
        self.assertEqual(3,len(obsolete))
        self.assertFalse(plan(copies,[])[2]['ready'])
        self.assertFalse(plan(copies,[copies[0].row])[2]['ready'])
        self.assertFalse(plan(copies,[active,active|{'name':'missing.exe'}])[2]['ready'])
        self.assertIsNone(artifact(copies[0].key.replace('distribution/','companies/')))
        self.assertIsNone(artifact(copies[0].key.replace('.exe','.xml')))

    @unittest.skipUnless(os.getenv('ESCRITURA_MINIO_TEST_ENDPOINT'), 'Requer MinIO de teste')
    def test_retention_two_versions_same_version_rebuild_and_retired_objects_in_versioned_bucket(self):
        bucket = 'retencao-' + uuid4().hex[:12]
        self.enterContext(patch.dict(os.environ, {
            'ESCRITURA_MINIO_ENDPOINT': os.environ['ESCRITURA_MINIO_TEST_ENDPOINT'],
            'ESCRITURA_MINIO_ACCESS_KEY': os.environ['ESCRITURA_MINIO_TEST_KEY'],
            'ESCRITURA_MINIO_SECRET_KEY': os.environ['ESCRITURA_MINIO_TEST_SECRET'],
            'ESCRITURA_MINIO_BUCKET': bucket,
        }))
        store=MinioManager.from_env(operational=True)
        store.bucket_action(BucketAction(bucket=bucket,action='create'))
        def cleanup():
            root=store.xml(bucket=bucket,query={'versions':''})
            for node in root:
                if node.tag in ('Version','DeleteMarker'):
                    store.delete(Object(bucket=bucket,key=node.findtext('Key'),version_id=node.findtext('VersionId')))
            store.bucket_action(BucketAction(bucket=bucket,action='delete'))
        self.addCleanup(cleanup)
        store.set_versioning(Versioning(bucket=bucket,status='Enabled'))
        dist=installers.Distribution()
        for version in ('0.5.0','0.6.0','0.7.0'):
            self.synthetic_bundle(version,version.encode())
            dist.refresh(self.bundle,publish=True,clean=True)
        self.synthetic_bundle('0.7.0',b'different compilation of the same version')
        dist.refresh(self.bundle,publish=True,clean=True)
        self.assertEqual(2,len(inventory(store)))
        self.assertEqual({'0.6.0','0.7.0'},{c.row['version'] for c in dist.published.values()})
        raw=b'retired desktop installer'
        digest=sha256(raw).hexdigest()
        retired=f'distribution/escritura/0.9.1/{digest}/EscrituraIntegrada-0.9.1-windows-x64.zip'
        tax=Object(bucket=bucket,key='companies/1/2026/originals/'+digest)
        unknown=Object(bucket=bucket,key='distribution/custom/attachment.zip')
        for obj in (tax,unknown):
            store.put(obj,raw)
        for _ in range(2):
            with store.request('PUT',bucket=bucket,key=retired,body=raw,extra={'x-amz-meta-sha256':digest}):
                pass
        self.assertEqual(2,dist.refresh(self.bundle)['removable'])
        app=create_app(str(self.root/'data'))
        # Drive the manual action before the next lifespan publication.
        with patch.object(installers,'publish_to_minio',new_callable=AsyncMock):
            with TestClient(app) as client:
                self.assertEqual(401,client.post('/api/downloads/retention').status_code)
                login=client.post('/api/setup',json={'username':'fixture','password':'Retencao-fixture-123!'})
                self.assertEqual(200,login.status_code,login.text)
                self.assertEqual(403,client.post('/api/downloads/retention').status_code)
                client.headers['X-CSRF-Token']=login.json()['csrf_token']
                cleaned=client.post('/api/downloads/retention')
                self.assertEqual(200,cleaned.status_code,cleaned.text)
                report=cleaned.json()
                self.assertEqual(0,report['removable'])
                self.assertEqual(2*len(raw),report['history'][0]['bytes'])
                previous=client.get('/api/downloads/EscrituraSync-0.6.0-windows-x64.exe')
                self.assertEqual(b'0.6.0',previous.content)
                self.assertEqual(b'0.7.0',client.get('/api/downloads/EscrituraSync-0.7.0-windows-x64.exe').content)
                user=client.post('/api/users',json={'username':'reader','password':'Leitura-fixture-123!','role':'viewer'})
                self.assertLess(user.status_code,300,user.text)
                self.assertEqual(200,client.post('/api/logout').status_code)
                reader=client.post('/api/login',json={'username':'reader','password':'Leitura-fixture-123!'})
                self.assertEqual(200,reader.status_code,reader.text)
                client.headers['X-CSRF-Token']=reader.json()['csrf_token']
                self.assertEqual(200,client.get('/api/downloads').status_code)
                self.assertEqual(403,client.get('/api/downloads/retention').status_code)
                self.assertEqual(403,client.post('/api/downloads/retention').status_code)
        self.assertEqual(len(raw),store.metadata(tax)['size'])
        self.assertEqual(len(raw),store.metadata(unknown)['size'])
        self.assertFalse(any(n.findtext('Key')==retired for n in store.xml(bucket=bucket,query={'versions':''})))

    @unittest.skipUnless(os.getenv('ESCRITURA_MINIO_TEST_ENDPOINT'), 'Requer MinIO de teste')
    def test_mirror_is_private_idempotent_and_serves_the_exact_payload(self):
        bucket = 'instaladores-' + uuid4().hex[:12]
        self.enterContext(patch.dict(os.environ, {
            'ESCRITURA_MINIO_ENDPOINT': os.environ['ESCRITURA_MINIO_TEST_ENDPOINT'],
            'ESCRITURA_MINIO_ACCESS_KEY': os.environ['ESCRITURA_MINIO_TEST_KEY'],
            'ESCRITURA_MINIO_SECRET_KEY': os.environ['ESCRITURA_MINIO_TEST_SECRET'],
            'ESCRITURA_MINIO_BUCKET': bucket,
            'ESCRITURA_MINIO_MANAGER_ACCESS_KEY': 'other',
            'ESCRITURA_MINIO_MANAGER_SECRET_KEY': 'invalid-admin-key',
        }))
        store = MinioManager.from_env(operational=True)
        store.bucket_action(BucketAction(bucket=bucket, action='create'))
        self.addCleanup(store.bucket_action, BucketAction(bucket=bucket, action='delete'))
        prepare(self.source, self.bundle, '0.5.0')
        rows = installers.catalog()
        for row in rows:
            self.addCleanup(store.delete, installers.target_for(store, row))
        installers.mirror()
        installers.mirror()
        self.assertEqual(len(rows), 4)
        for row in rows:
            target = installers.target_for(store, row)
            self.assertTrue(installers.verified(store, target, row))
            with store.request('GET', bucket=bucket, key=target.key) as reply:
                self.assertEqual(sha256(reply.read()).hexdigest(), row['sha256'])
        # Exercise the authenticated HTTP route with the downloaded S3 stream.
        with TestClient(create_app(str(self.root / 'data'))) as client:
            login = client.post('/api/setup', json={'username': 'operador', 'password': 'Acesso-Teste-123!'})
            self.assertEqual(login.status_code, 200, login.text)
            with patch('app.installers.FileResponse', side_effect=AssertionError('Usou pacote local')):
                response = client.get('/api/downloads/' + rows[0]['name'])
            self.assertEqual(sha256(response.content).hexdigest(), rows[0]['sha256'])
