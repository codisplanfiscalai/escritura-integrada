"""Optional per-user web TOTP. Persistent verification and session issuance share one write transaction."""
import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .core import DomainError, audit, digest, pack, text

TTL = 300
LIMIT = 5
PATH = "/api/account/mfa"
LOGIN = "/api/login/mfa"
ACCOUNT_ROUTES = {PATH, PATH + "/enroll", PATH + "/confirm", PATH + "/disable"}


def _get(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _put(conn, key, value):
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, pack(value)))


def _delete(conn, key):
    conn.execute("DELETE FROM meta WHERE key=?", (key,))


def _otp(secret, step):
    raw = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = raw[-1] & 15
    return f"{(int.from_bytes(raw[offset:offset+4], 'big') & 0x7fffffff) % 1000000:06d}"


def _match(secret, code, last, now):
    if not re.fullmatch(r"[0-9]{6}", code):
        return None
    current = int(now) // 30
    steps = (step for step in (current-1, current, current+1) if step >= 0 and step > last)
    return max((step for step in steps if hmac.compare_digest(code, _otp(secret, step))), default=None)


class WebMFA:
    def __init__(self, core):
        self.core = core
        self.db = core.db

    def _cipher(self, conn, uid, nonce, create=False):
        from .reception_vault import CompanyA1Vault
        try:
            from Cryptodome.Cipher import AES
            installation = _get(conn, "web_mfa_vault_id")
            if installation is None and create:
                installation = secrets.token_hex(16)
                _put(conn, "web_mfa_vault_id", installation)
                key = CompanyA1Vault(self.db).key(installation, create=True)
            else:
                key = CompanyA1Vault(self.db).key(installation)
            cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
            cipher.update(f"escritura:web-mfa:v1:{uid}".encode())
            return cipher
        except (ImportError, OSError, ValueError, DomainError):
            raise DomainError("Cofre da verificação em duas etapas indisponível.", 503, "mfa_vault_unavailable") from None

    def _encrypt(self, conn, uid, secret):
        nonce = secrets.token_bytes(12)
        ciphertext, tag = self._cipher(conn, uid, nonce, create=True).encrypt_and_digest(secret)
        return (nonce + tag + ciphertext).hex()

    def _decrypt(self, conn, uid, envelope):
        try:
            raw = bytes.fromhex(envelope)
            return self._cipher(conn, uid, raw[:12]).decrypt_and_verify(raw[28:], raw[12:28])
        except (TypeError, ValueError):
            raise DomainError("Cofre da verificação em duas etapas indisponível.", 503, "mfa_vault_unavailable") from None

    @staticmethod
    def factor(conn, uid):
        return _get(conn, f"web_mfa_factor:{uid}")

    def start_login(self, conn, user):
        uid = user["id"]
        self._guard(conn, uid)
        token = secrets.token_urlsafe(32)
        _put(conn, f"web_mfa_login:{uid}", {"hash": digest(token.encode()), "expires": time.time()+TTL,
                                           "version": user["version"]})
        return {"authenticated": False, "mfa_required": True, "challenge": f"{uid}.{token}", "expires_in": TTL}

    @staticmethod
    def _guard(conn, uid):
        item = _get(conn, f"web_mfa_attempts:{uid}")
        if item and item["until"] > time.time() and item["count"] >= LIMIT:
            raise DomainError("Muitas tentativas. Aguarde alguns minutos e tente novamente.", 429, "mfa_rate_limited")
        return item if item and item["until"] > time.time() else None

    def _failure(self, conn, uid):
        item = self._guard(conn, uid) or {"count": 0, "until": time.time()+TTL}
        item["count"] += 1
        if item["count"] >= LIMIT:
            item["until"] = time.time()+TTL
        _put(conn, f"web_mfa_attempts:{uid}", item)

    def _consume(self, conn, uid, factor, code):
        if re.fullmatch(r"[0-9]{6}", code):
            step = _match(self._decrypt(conn, uid, factor["secret"]), code, factor["last"], time.time())
            if step is None:
                return False
            factor["last"] = step
        elif re.fullmatch(r"[0-9A-F]{6}(?:-[0-9A-F]{6}){2}", code.upper()):
            hashed = digest(code.upper().encode())
            stored = next((item for item in factor["recovery"] if hmac.compare_digest(item, hashed)), None)
            if stored is None:
                return False
            factor["recovery"].remove(stored)
        else:
            return False
        _put(conn, f"web_mfa_factor:{uid}", factor)
        _delete(conn, f"web_mfa_attempts:{uid}")
        return True

    def finish_login(self, payload):
        challenge = text(payload.get("challenge"), "Desafio", True, 90)
        code = text(payload.get("code"), "Código", True, 64)
        match = re.fullmatch(r"([1-9][0-9]{0,18})\.([A-Za-z0-9_-]{43})", challenge)
        expired = DomainError("Verificação expirada. Informe usuário e senha novamente.", 401, "mfa_expired")
        if not match:
            raise expired
        uid, token = int(match[1]), match[2]
        if uid > 2**63-1:
            raise expired
        with self.db.transaction() as conn:
            pending = _get(conn, f"web_mfa_login:{uid}")
            user = conn.execute("SELECT version,active FROM users WHERE id=?", (uid,)).fetchone()
            factor = self.factor(conn, uid)
            if (not pending or not user or not user["active"] or not factor or pending["expires"] <= time.time()
                    or pending["version"] != user["version"]
                    or not hmac.compare_digest(pending["hash"], digest(token.encode()))):
                raise expired
            self._guard(conn, uid)
            if self._consume(conn, uid, factor, code):
                _delete(conn, f"web_mfa_login:{uid}")
                return self.core._new_session(conn, uid)
            self._failure(conn, uid)
        raise DomainError("Código inválido ou já utilizado.", 401, "mfa_invalid")

    def status(self, uid):
        with self.db.read() as conn:
            factor = self.factor(conn, uid)
            return {"enabled": bool(factor), "recovery_remaining": len(factor["recovery"]) if factor else 0}

    def _account(self, conn, uid):
        if self.core.demo:
            raise DomainError("A demonstração não permite alterar a verificação em duas etapas.", 403, "mfa_demo")
        self._guard(conn, uid)
        user = conn.execute("SELECT username,password_hash,active FROM users WHERE id=?", (uid,)).fetchone()
        if not user or not user["active"]:
            raise DomainError("Sessão inválida.", 401, "unauthenticated")
        return user

    def enroll(self, uid, session, payload):
        password = text(payload.get("password"), "Senha atual", True, 256)
        with self.db.transaction() as conn:
            user = self._account(conn, uid)
            if self.factor(conn, uid):
                raise DomainError("A verificação em duas etapas já está ativa.", 409, "mfa_enabled")
            if self.core._password_valid(password, user["password_hash"]):
                secret = secrets.token_bytes(20)
                _put(conn, f"web_mfa_enroll:{uid}", {"secret": self._encrypt(conn, uid, secret),
                    "session": digest(session.encode()), "expires": time.time()+TTL})
                from .installation_identity import _row
                import qrcode
                issuer = _row(conn)["short_name"].replace(":", " ").strip() or "Escriture"
                account = user["username"].replace(":", " ")
                manual = base64.b32encode(secret).decode()
                uri = "otpauth://totp/" + quote(issuer+":"+account, safe="") + "?" + urlencode(
                    {"secret":manual,"issuer":issuer,"algorithm":"SHA1","digits":6,"period":30})
                qr = qrcode.make(uri, box_size=4, border=4)
                buffer = io.BytesIO()
                qr.save(buffer, format="PNG")
                return {"secret": manual,"issuer":issuer,"account":user["username"],"expires_in":TTL,
                        "qr": "data:image/png;base64,"+base64.b64encode(buffer.getvalue()).decode()}
            self._failure(conn, uid)
        raise DomainError("Senha atual incorreta.", 400, "mfa_password_invalid")

    def confirm(self, uid, session, payload):
        code = text(payload.get("code"), "Código", True, 64)
        with self.db.transaction() as conn:
            user = self._account(conn, uid)
            pending = _get(conn, f"web_mfa_enroll:{uid}")
            if self.factor(conn, uid):
                raise DomainError("A verificação em duas etapas já está ativa.", 409, "mfa_enabled")
            if not pending or pending["expires"] <= time.time() or not hmac.compare_digest(pending["session"], digest(session.encode())):
                raise DomainError("Configuração expirada. Gere uma nova chave.", 409, "mfa_enrollment_expired")
            step = _match(self._decrypt(conn, uid, pending["secret"]), code, -1, time.time())
            if step is not None:
                codes = ["-".join(secrets.token_hex(3).upper() for _ in range(3)) for _ in range(10)]
                _put(conn, f"web_mfa_factor:{uid}", {"secret": pending["secret"], "last": step,
                    "recovery": [digest(item.encode()) for item in codes]})
                token, csrf = self._changed(conn, uid, session, user["username"], "mfa_enable")
                return token, {"enabled": True, "recovery_codes": codes, "csrf_token": csrf}
            self._failure(conn, uid)
        raise DomainError("Código inválido. Confira o horário do autenticador.", 400, "mfa_invalid")

    def disable(self, uid, session, payload):
        code = text(payload.get("code"), "Código", True, 64)
        password = text(payload.get("password"), "Senha atual", True, 256)
        with self.db.transaction() as conn:
            user = self._account(conn, uid)
            factor = self.factor(conn, uid)
            if not factor:
                raise DomainError("A verificação em duas etapas não está ativa.", 409, "mfa_disabled")
            if self.core._password_valid(password, user["password_hash"]) and self._consume(conn, uid, factor, code):
                _delete(conn, f"web_mfa_factor:{uid}")
                token, csrf = self._changed(conn, uid, session, user["username"], "mfa_disable")
                return token, {"enabled": False, "csrf_token": csrf}
            self._failure(conn, uid)
        raise DomainError("Senha ou código inválido.", 400, "mfa_invalid")

    @staticmethod
    def _changed(conn, uid, session, actor, action):
        for name in ("enroll", "login", "attempts"):
            _delete(conn, f"web_mfa_{name}:{uid}")
        # Rotate even the current credential, retaining only its workspace and expiry.
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        previous, replacement = digest(session.encode()), digest(token.encode())
        conn.execute("""INSERT INTO sessions(token_hash,user_id,csrf_token,active_company_id,period,expires_at,created_at,module)
                        SELECT ?,user_id,?,active_company_id,period,expires_at,created_at,module FROM sessions
                        WHERE token_hash=? AND user_id=?""", (replacement, csrf, previous, uid))
        conn.execute("""INSERT INTO session_contexts(token_hash,company_id,module,period)
                        SELECT ?,company_id,module,period FROM session_contexts WHERE token_hash=?""",
                     (replacement, previous))
        conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (uid, replacement))
        audit(conn, None, actor, action, "user", uid)
        return token, csrf
