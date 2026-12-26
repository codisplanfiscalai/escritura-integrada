"""Synthetic authentication, rollback and concurrency boundaries for optional web MFA."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import base64
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import COOKIE, create_app
from app.web_mfa import _otp
from tests.test_postgres_operational import DSN, PostgresFixture


class WebMfaTests(unittest.TestCase):
    credentials = {"username": "operador-teste", "password": "Teste-2FA-local!"}
    path = "/api/account/mfa"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name)/"keys"
        override = patch.dict(os.environ, {"ESCRITURA_RECEPTION_VAULT_DIR": str(self.vault)})
        override.start()
        self.addCleanup(override.stop)
        self.app = create_app(Path(self.tmp.name)/"db")
        self.client = self.new_client()
        response = self.client.post("/api/setup", json=self.credentials)
        self.assertEqual(response.status_code, 200, response.text)
        self.client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        self.step = int(time.time())//30

    def new_client(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        return client

    def enroll(self):
        response = self.client.post(self.path+"/enroll", json={"password": self.credentials["password"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        secret = response.json()["secret"]
        return secret, _otp(base64.b32decode(secret), self.step)

    def activate(self):
        secret, code = self.enroll()
        response = self.client.post(self.path+"/confirm", json={"code":code})
        self.assertEqual(response.status_code, 200, response.text)
        self.client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        codes = response.json()["recovery_codes"]
        self.assertEqual(len(set(codes)), 10)
        return secret, code, codes

    def challenge(self, client):
        r = client.post("/api/login", json=self.credentials)
        self.assertEqual(r.status_code, 202, r.text)
        self.assertTrue(r.json()["mfa_required"])
        self.assertNotIn(COOKIE, client.cookies)
        self.assertFalse(client.get("/api/session").json()["authenticated"])
        self.assertEqual(client.get("/api/companies").status_code, 401)
        return r.json()["challenge"]

    def test_mfa_does_not_require_human_session_for_existing_sync_token_after_restart(self):
        from app.core import cnpj_digits
        base = "123456780001"
        company = self.client.post("/api/companies", json={"code":"MFA-SYNC", "name":"Empresa fictícia",
            "tax_id":base+cnpj_digits(base), "regime":"outros", "state":"SP", "create_default_accounts":True})
        self.assertEqual(company.status_code,201,company.text)
        cid = company.json()["id"]
        self.assertEqual(self.client.post("/api/context",json={"company_id":cid,"period":"2026-11"}).status_code,200)
        issued = self.client.post(f"/api/companies/{cid}/integrations/monitor",json={"name":"Agente teste"})
        self.assertEqual(issued.status_code,201,issued.text)
        credentials = {"Authorization":"Bearer "+issued.json()["token"]}
        url = "/integrations/v1/sync/binding"
        self.assertEqual(self.new_client().get(url,headers=credentials).status_code,200)
        self.activate()
        with TestClient(create_app(Path(self.tmp.name)/"db")) as restarted:
            received = restarted.get(url,headers=credentials)
            self.assertEqual(received.status_code,200,received.text)
            self.assertEqual(received.json()["installation_id"],issued.json()["id"])
            self.assertFalse(restarted.get("/api/session").json()["authenticated"])

    def test_rfc_totp_vector_and_lost_key_recovery(self):
        # RFC 6238 Appendix B uses eight digits; the six-digit suffix is unchanged.
        self.assertEqual(_otp(b"12345678901234567890", 59//30), "287082")
        _, _, codes = self.activate()
        browser = self.new_client()
        challenge = self.challenge(browser)
        with patch("app.web_mfa.time.time", return_value=time.time()+301):
            expired = browser.post("/api/login/mfa",json={"challenge":challenge,"code":codes[0]})
        self.assertEqual(expired.json()["code"], "mfa_expired")
        for key in self.vault.iterdir():
            key.unlink()
        challenge = self.challenge(browser)
        totp = browser.post("/api/login/mfa",json={"challenge":challenge,"code":"287082"})
        self.assertEqual(totp.status_code, 503)
        self.assertFalse(browser.get("/api/session").json()["authenticated"])
        recovery = browser.post("/api/login/mfa",json={"challenge":challenge,"code":codes[0]})
        self.assertEqual(recovery.status_code, 200, recovery.text)

    def test_mfa_optional_and_csrf_and_enrollment_session_binding(self):
        second = self.new_client()
        r = second.post("/api/login", json=self.credentials)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["authenticated"])
        secret, code = self.enroll()
        self.assertFalse(self.client.get(self.path).json()["enabled"])
        self.assertEqual(second.post(self.path+"/confirm", json={"code":code}).status_code, 403)
        second.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        self.assertEqual(second.post(self.path+"/confirm", json={"code":code}).status_code, 409)
        old_token = self.client.cookies[COOKIE]
        enabled = self.client.post(self.path+"/confirm", json={"code":code})
        self.assertEqual(enabled.status_code, 200, enabled.text)
        self.assertNotEqual(self.client.cookies[COOKIE], old_token)
        self.assertFalse(self.app.state.core.session(old_token)["authenticated"])
        self.assertFalse(second.get("/api/session").json()["authenticated"])
        with self.app.state.db.read() as db:
            values = [r[0] for r in db.execute("SELECT value FROM meta WHERE key LIKE 'web_mfa_%'")]
        for item in values:
            self.assertNotIn(secret, item)
            self.assertNotIn(enabled.json()["recovery_codes"][0], item)
        self.assertTrue(self.vault.exists())

    def test_challenge_and_recovery_are_single_use_and_login_supports_totp(self):
        secret, enrollment_code, codes = self.activate()
        client = self.new_client()
        challenge = self.challenge(client)
        response = client.post("/api/login/mfa", json={"challenge":challenge,"code":enrollment_code})
        self.assertEqual(response.json()["code"], "mfa_invalid")
        # Next valid window; clock traversal independent of CI speed.
        with patch("app.web_mfa.time.time", return_value=(self.step+1)*30+1):
            code = _otp(base64.b32decode(secret), self.step+1)
            response = client.post("/api/login/mfa", json={"challenge":challenge,"code":code})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()["authenticated"])
            other = self.new_client()
            current = self.challenge(other)
            reused = other.post("/api/login/mfa", json={"challenge":current,"code":code})
            self.assertEqual(reused.json()["code"], "mfa_invalid")
            def single_attempt(_):
                c = TestClient(self.app)
                try:
                    return c.post("/api/login/mfa", json={"challenge":current,"code":codes[0]}).status_code
                finally:
                    c.close()
            with ThreadPoolExecutor(2) as executor:
                self.assertEqual(sorted(executor.map(single_attempt, range(2))), [200, 401])
            next_challenge = self.challenge(other)
            reused = other.post("/api/login/mfa",json={"challenge":next_challenge,"code":codes[0]})
            self.assertEqual(reused.json()["code"], "mfa_invalid")
        self.assertEqual(self.client.get(self.path).json()["recovery_remaining"], 9)

    def test_attempts_survive_new_challenge_password_reset_and_disable_require_proof(self):
        _, _, codes = self.activate()
        with self.app.state.db.transaction() as conn:
            conn.execute("UPDATE users SET version=version+1 WHERE username=?", (self.credentials["username"],))
        third = self.new_client()
        challenge = self.challenge(third)
        with self.app.state.db.transaction() as conn:
            conn.execute("UPDATE users SET version=version+1 WHERE username=?", (self.credentials["username"],))
        expired = third.post("/api/login/mfa",json={"challenge":challenge,"code":codes[0]})
        self.assertEqual(expired.json()["code"], "mfa_expired")
        for _ in range(5):
            challenge = self.challenge(third)
            self.assertEqual(third.post("/api/login/mfa",json={"challenge":challenge,"code":"incorrect"}).status_code, 401)
        self.assertEqual(third.post("/api/login",json=self.credentials).status_code, 429)
        with patch("app.web_mfa.time.time", return_value=time.time()+301):
            wrong = self.client.post(self.path+"/disable",json={"password":"errada","code":codes[0]})
            self.assertEqual(wrong.status_code, 400)
            correct = self.client.post(self.path+"/disable",json={"password":self.credentials["password"],"code":codes[0]})
            self.assertEqual(correct.status_code, 200, correct.text)
            self.assertFalse(self.client.get(self.path).json()["enabled"])
            self.assertEqual(third.post("/api/login",json=self.credentials).status_code, 200)


@unittest.skipUnless(DSN, "Requires disposable PostgreSQL 17")
class PostgresWebMfaTests(PostgresFixture, WebMfaTests):
    pass


if __name__ == "__main__":
    unittest.main()
