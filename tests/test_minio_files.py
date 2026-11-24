import hashlib
import os
import unittest
from unittest.mock import patch

from app.core import DomainError
from app.object_store import MinioFiles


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
