"""Conferência da cadeia de entrega com instaladores sintéticos."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app import installers
from app.api import create_app
from app.minio_manager import BucketAction, MinioManager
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
