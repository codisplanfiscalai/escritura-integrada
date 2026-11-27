"""Admin inventory, validity alerts and explicit export for company A1 files."""
import base64
from collections import OrderedDict
from datetime import datetime, timezone
import hmac
import math
from threading import Lock
import time

from fastapi import Body, Request
from fastapi.responses import Response

from .core import DomainError, audit, digest
from .permissions import require
from .reception_credentials import inspect_a1
from .reception_vault import CompanyA1Vault, SCOPE

# Old vault entries predate the public metadata. Keep only verified public
# fingerprints and dates in memory, never an A1 file or password.
legacy = OrderedDict()
legacy_lock = Lock()


def metadata(vault, company, stored, installation):
    key = (installation['value'] if installation else None, company['id'], company['tax_id'], stored['request_hash'])
    with legacy_lock:
        cached = legacy.get(key)
        if cached:
            legacy.move_to_end(key)
            return cached
    if not installation:
        return None
    try:
        secret = vault.decrypt(company, stored, installation)
        public = inspect_a1(base64.b64decode(secret['pfx'], validate=True), secret['password'])
    except (DomainError, KeyError, TypeError, ValueError):
        return None
    with legacy_lock:
        legacy[key] = public
        if len(legacy) > 1024:
            legacy.popitem(last=False)
    return public


def with_validity(info, clock):
    if not info['configured']:
        return info | {'status': 'missing', 'days_left': None}
    cert = info.get('certificate')
    if not cert:
        return info | {'status': 'unavailable', 'days_left': None}
    remaining = (datetime.fromisoformat(cert['valid_until']) - clock).total_seconds()
    if remaining <= 0:
        state = 'expired'
    elif datetime.fromisoformat(cert['valid_from']) > clock:
        state = 'future'
    else:
        state = 'expiring' if remaining <= 30 * 86400 else 'valid'
    days = math.ceil(remaining / 86400) if remaining > 0 else math.floor(remaining / 86400)
    return info | {'status': state, 'days_left': days}


def inventory(db, uid, cid=None):
    vault = CompanyA1Vault(db)
    with db.read(snapshot=True) as conn:
        if cid is not None:
            vault.access(conn, cid, uid)
        else:
            require(conn, uid, None, admin=True)
        installation = conn.execute("SELECT value FROM meta WHERE key='reception_vault_id'").fetchone()
        sql = """SELECT c.id,c.name,c.code,c.tax_id,o.result_json,o.request_hash
                 FROM companies c LEFT JOIN operations o ON o.company_id=c.id AND o.scope=? AND o.key='a1'"""
        where = ' WHERE c.id=?' if cid is not None else ''
        params = (SCOPE,cid) if cid is not None else (SCOPE,)
        companies = conn.execute(sql + where + ' ORDER BY c.code,c.id', params).fetchall()
    clock = datetime.now(timezone.utc)
    items = []
    for company in companies:
        stored = company if company['result_json'] else None
        details = vault.public(stored)
        if stored and not details.get('certificate'):
            details['certificate'] = metadata(vault, company, stored, installation)
        items.append(with_validity({**details, **{key: company[key] for key in ('id','name','code','tax_id')}}, clock))
    return items


def export(db, uid, cid, actor, payload):
    if (set(payload) != {'version','password'} or type(payload['version']) is not int
            or not isinstance(payload['password'],str) or not 0 < len(payload['password']) <= 4096
            or '\0' in payload['password']):
        raise DomainError('Informe a senha original de proteção do A1 e a versão instalada.')
    vault = CompanyA1Vault(db)
    attempt_key = digest(['certificate-export', uid, cid])
    stamp = time.time()
    with db.transaction() as conn:
        require(conn, uid, cid, admin=True)
        company = vault.access(conn,cid,uid)
        attempt = conn.execute('SELECT failures,locked_until FROM login_attempts WHERE attempt_key=?', (attempt_key,)).fetchone()
        if attempt and attempt['locked_until'] > stamp:
            raise DomainError('Muitas tentativas. Aguarde alguns minutos.', 429, 'rate_limited')
        stored = vault.row(conn,cid)
        if not stored:
            raise DomainError('Certificado A1 ainda não cadastrado.',404)
        public = vault.public(stored)
        if public['version'] != payload['version']:
            raise DomainError('O certificado foi alterado. Atualize a lista e confira a versão.',409,'stale_version')
        installation = conn.execute("SELECT value FROM meta WHERE key='reception_vault_id'").fetchone()
        secret = vault.decrypt(company,stored,installation)
        password = secret['password']
        if password and hmac.compare_digest(password.encode(),payload['password'].encode()):
            raw = base64.b64decode(secret['pfx'],validate=True)
            conn.execute('DELETE FROM login_attempts WHERE attempt_key=?',(attempt_key,))
            audit(conn,cid,actor,'export','reception-a1',cid,{'version':public['version']})
            return raw, f"a1-empresa-{cid}.pfx"
        failures = attempt['failures'] + 1 if attempt and not attempt['locked_until'] else 1
        conn.execute('''INSERT INTO login_attempts(attempt_key,failures,locked_until) VALUES(?,?,?)
            ON CONFLICT(attempt_key) DO UPDATE SET failures=excluded.failures,locked_until=excluded.locked_until''',
            (attempt_key,failures,stamp+300 if failures>=5 else 0))
    raise DomainError('Senha de proteção do A1 inválida para exportação.',403,'invalid_certificate_password')


def register(app, core, actor):
    @app.get('/api/certificates')
    def all_certificates(request: Request):
        return {'items': inventory(core.db, request.state.session['user']['id'])}

    @app.get('/api/companies/{cid}/certificate')
    def company_certificate(cid: int, request: Request):
        return inventory(core.db, request.state.session['user']['id'], cid)[0]

    @app.post('/api/certificates/{cid}/download')
    def download(cid: int, request: Request, payload: dict = Body(...)):
        if core.demo:
            raise DomainError('Exportação de A1 indisponível na demonstração.',403,'forbidden')
        raw, name = export(core.db,request.state.session['user']['id'],cid,actor(request),payload)
        return Response(raw,media_type='application/x-pkcs12',headers={
            'Content-Disposition':f'attachment; filename="{name}"', 'Cache-Control':'no-store',
            'Pragma':'no-cache','X-Content-Type-Options':'nosniff'})
