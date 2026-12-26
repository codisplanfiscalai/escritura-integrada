"""Readiness is independent of browser sessions and never leaks database details."""
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import __version__
from app.api import COOKIE, create_app


class HealthProbeTests(unittest.TestCase):
    def setUp(self):
        data = self.enterContext(TemporaryDirectory())
        self.app = create_app(data_dir=data)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.client.cookies.set(COOKIE, 'unrelated-stale-browser-session')

    def test_health_ignores_browser_cookie_and_preserves_contract(self):
        with patch.object(self.app.state.core, 'session', side_effect=AssertionError('session lookup')) as session:
            response = self.client.get('/api/health')
        session.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'version': __version__, 'demo': False})
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
        self.assertNotIn('Set-Cookie', response.headers)

    def test_failure_with_cookie_is_sanitized_503_and_next_check_recovers(self):
        with patch.object(self.app.state.db, 'read', side_effect=sqlite3.OperationalError('internal file secret')) as read:
            response = self.client.get('/api/health')
            read.assert_called_once_with()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['code'], 'database_unavailable')
        self.assertNotIn('internal file secret', response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(self.client.get('/api/health').status_code, 200)

    def test_session_and_neighbor_routes_keep_existing_middleware(self):
        response = self.client.get('/api/session')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['authenticated'])
        response = self.client.get('/api/companies')
        self.assertEqual(response.status_code, 401)
        response = self.client.post('/api/health', headers={'Origin': 'https://other.example'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'invalid_origin')
