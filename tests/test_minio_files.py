import hashlib
from contextlib import closing
import os
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.core import DomainError
from app.object_store import MinioFiles, prepare_startup


class MinioFilesTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, ESCRITURA_MINIO_ENDPOINT='http://minio:9000',
                        ESCRITURA_MINIO_BUCKET='arquivos', ESCRITURA_MINIO_ACCESS_KEY='fixture',
                        ESCRITURA_MINIO_SECRET_KEY='fixture'):
            self.store = MinioFiles()
        self.data = b'fixture'
        self.row = dict(company_id=1, year=2026, category='originals', content=self.data,
                        sha256=hashlib.sha256(self.data).hexdigest())

    def test_immutable_upload_requires_verified_readback_even_on_concurrent_create(self):
        for code in (200, 412):
            with patch.object(self.store, 'request', side_effect=[(404,b''), (code,b''), (200,self.data)]) as request:
                self.assertEqual(self.store.read_or_copy(self.row), self.data)
                self.assertEqual(request.call_args_list[1].kwargs['extra'], {'if-none-match':'*'})
                self.assertEqual(request.call_args_list[2].args[0], 'GET')

    def test_corruption_or_denied_access_never_overwrites(self):
        for status in (200,403,503):
            with patch.object(self.store, 'request', return_value=(status,b'broken')) as request:
                with self.assertRaises(DomainError):
                    self.store.read_or_copy(self.row)
                request.assert_called_once()

    def test_first_sync_restarts_and_recreated_bucket(self):
        conn = self.enterContext(closing(sqlite3.connect(':memory:')))
        conn.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db = SimpleNamespace(settings=SimpleNamespace(schema='restored'), transaction=lambda: conn)
        report = {'verified_objects':1,'bytes':7}
        with patch('app.object_store.sync', return_value=report) as sync, \
                patch.object(self.store,'request',side_effect=[(404,b''),(200,b''),(200,b''),(404,b''),(200,b'')]):
            self.assertEqual(report, prepare_startup(db,self.store))
            self.assertIsNone(prepare_startup(db,self.store))
            sync.assert_called_once_with(db,self.store)
            self.assertEqual(report, prepare_startup(db,self.store))
            self.assertEqual(2, sync.call_count)
        db.settings.schema = 'another_restored_schema'
        with patch('app.object_store.sync', return_value=report) as sync, \
                patch.object(self.store,'request',return_value=(200,b'')):
            self.assertEqual(report, prepare_startup(db,self.store))
            sync.assert_called_once_with(db,self.store)

    def test_interrupted_reconciliation_retries_and_never_marks_ready(self):
        conn = self.enterContext(closing(sqlite3.connect(':memory:')))
        conn.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db = SimpleNamespace(settings=SimpleNamespace(schema='restored'), transaction=lambda: conn)
        failure = DomainError('Arquivo divergente',409,'file_integrity')
        report = {'verified_objects':1,'bytes':7}
        with patch('app.object_store.sync', side_effect=[report,failure,report]) as sync, \
                patch.object(self.store,'request',side_effect=[(200,b''),(404,b''),(200,b''),(503,b''),(200,b'')]), \
                patch('time.sleep') as pause:
            self.assertEqual(report, prepare_startup(db,self.store))
            with self.assertRaisesRegex(DomainError,'divergente'):
                prepare_startup(db,self.store)
            self.assertIsNone(conn.execute('SELECT key FROM meta').fetchone())
            self.assertEqual(report, prepare_startup(db,self.store,pause=pause))
            pause.assert_called_once_with(2)
            self.assertEqual(3, sync.call_count)

    def test_preprovisioned_bucket_never_attempts_creation(self):
        with patch.object(self.store,'request',return_value=(404,b'')) as request:
            with self.assertRaises(DomainError):
                self.store.prepare_bucket(create=False)
            request.assert_called_once_with('HEAD')
