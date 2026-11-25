"""Vínculos explícitos entre a empresa escriturada, o escritório e o contador."""
from __future__ import annotations

import json

from fastapi import Body, Request

from .core import DomainError, audit, pack
from .permissions import require

# The PostgreSQL migration uses the same relations with native FK types.
SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounting_offices (
    company_id INTEGER PRIMARY KEY REFERENCES companies(id)
);
CREATE TABLE IF NOT EXISTS company_accounting_responsibility (
    company_id INTEGER PRIMARY KEY REFERENCES companies(id),
    office_company_id INTEGER REFERENCES accounting_offices(company_id),
    accountant_id INTEGER REFERENCES shared_registrations(id),
    CHECK(office_company_id IS NOT NULL OR accountant_id IS NOT NULL)
);
"""


def _identifier(value, label):
    if value is None:
        return None
    if type(value) is not int or value < 1 or value > 9_223_372_036_854_775_807:
        raise DomainError(f'Identificação inválida para {label}.', 422, 'accounting_responsibility_invalid')
    return value


def _office_ids(values):
    if not isinstance(values, list):
        raise DomainError('Informe a lista de empresas que representam escritórios.', 422)
    ids = {_identifier(value, 'o escritório') for value in values}
    if None in ids:
        raise DomainError('Informe somente empresas cadastradas na lista de escritórios.', 422)
    return ids


DEFAULT_KEY = 'accounting_responsibility_defaults'


def defaults(conn):
    row = conn.execute('SELECT value FROM meta WHERE key=?', (DEFAULT_KEY,)).fetchone()
    return json.loads(row['value']) if row else {'office_company_id': None, 'accountant_id': None}


def save_defaults(conn, value, actor):
    if not isinstance(value, dict) or set(value) != {'office_company_id', 'accountant_id'}:
        raise DomainError('Informe o escritório e o contador padrão.', 422)
    office_id = _identifier(value['office_company_id'], 'o escritório')
    accountant_id = _identifier(value['accountant_id'], 'o contador')
    if office_id is not None and not conn.execute('SELECT 1 FROM accounting_offices WHERE company_id=?', (office_id,)).fetchone():
        raise DomainError('Selecione um escritório cadastrado.', 422, 'accounting_office_missing')
    if accountant_id is not None and not conn.execute(
        "SELECT 1 FROM shared_registrations WHERE id=? AND kind='accountant' AND active=1", (accountant_id,),
    ).fetchone():
        raise DomainError('Selecione um contador ativo.', 422, 'accounting_professional_missing')
    before = defaults(conn)
    after = {'office_company_id': office_id, 'accountant_id': accountant_id}
    if before != after:
        conn.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (DEFAULT_KEY, pack(after)))
        audit(conn, None, actor, 'update', 'accounting_responsibility', 'defaults', {'before': before, 'after': after})
    return after


def office_directory(conn):
    return [dict(row) for row in conn.execute("""
        SELECT c.id AS company_id, c.code, c.name, c.tax_id
        FROM accounting_offices o JOIN companies c ON c.id=o.company_id
        ORDER BY lower(c.name),c.id
    """)]


def save_directory(conn, payload, actor):
    selected = _office_ids(payload.get('company_ids'))
    expected = _office_ids(payload.get('expected_company_ids'))
    current = {office['company_id'] for office in office_directory(conn)}
    if current != expected:
        raise DomainError('A lista de escritórios mudou. Atualize antes de salvar.', 409, 'stale_accounting_offices')
    for company_id in sorted(selected - current):
        if not conn.execute('SELECT 1 FROM companies WHERE id=?', (company_id,)).fetchone():
            raise DomainError('Uma empresa selecionada não está cadastrada.', 422, 'accounting_office_missing')
        conn.execute('INSERT INTO accounting_offices(company_id) VALUES(?)', (company_id,))
        audit(conn, company_id, actor, 'include', 'accounting_office', company_id)
    for company_id in sorted(current - selected):
        if company_id == defaults(conn)['office_company_id']:
            raise DomainError('Altere o escritório padrão antes de removê-lo do cadastro.', 409,
                              'accounting_office_in_use')
        if conn.execute('SELECT 1 FROM company_accounting_responsibility WHERE office_company_id=? LIMIT 1',
                        (company_id,)).fetchone():
            raise DomainError('O escritório ainda é responsável por uma empresa. Reatribua o vínculo antes de removê-lo.',
                              409, 'accounting_office_in_use')
        conn.execute('DELETE FROM accounting_offices WHERE company_id=?', (company_id,))
        audit(conn, company_id, actor, 'remove', 'accounting_office', company_id)
    return office_directory(conn)


def assignments(conn):
    default = defaults(conn)
    result = {}
    rows = conn.execute("""
        SELECT c.id AS company_id, a.office_company_id, a.accountant_id,
               office.name AS office_name, r.name AS accountant_name
        FROM companies c
        LEFT JOIN company_accounting_responsibility a ON a.company_id=c.id
        LEFT JOIN companies office ON office.id=COALESCE(a.office_company_id,?)
        LEFT JOIN shared_registrations r ON r.id=COALESCE(a.accountant_id,?)
        WHERE a.company_id IS NOT NULL OR office.id IS NOT NULL OR r.id IS NOT NULL
    """, (default['office_company_id'], default['accountant_id']))
    for row in rows:
        result[row['company_id']] = dict(row) | {
            'office_default': row['office_company_id'] is None and row['office_name'] is not None,
            'accountant_default': row['accountant_id'] is None and row['accountant_name'] is not None,
        }
    return result


def save_assignment(conn, company_id, value, actor):
    if not isinstance(value, dict) or set(value) - {'office_company_id', 'accountant_id'}:
        raise DomainError('Informe o escritório e o contador responsáveis.', 422, 'accounting_responsibility_invalid')
    office_id = _identifier(value.get('office_company_id'), 'o escritório')
    accountant_id = _identifier(value.get('accountant_id'), 'o contador')
    old = conn.execute('SELECT office_company_id,accountant_id FROM company_accounting_responsibility WHERE company_id=?',
                       (company_id,)).fetchone()
    if (office_id, accountant_id) == ((old['office_company_id'], old['accountant_id']) if old else (None, None)):
        return
    if office_id is not None and not conn.execute('SELECT 1 FROM accounting_offices WHERE company_id=?', (office_id,)).fetchone():
        raise DomainError('Selecione um escritório da lista de empresas cadastradas como escritórios.',
                          422, 'accounting_office_missing')
    if accountant_id is not None and (not old or accountant_id != old['accountant_id']):
        candidate = conn.execute("SELECT 1 FROM shared_registrations WHERE id=? AND kind='accountant' AND active=1",
                                 (accountant_id,)).fetchone()
        if not candidate:
            raise DomainError('Selecione um contador ativo do cadastro de contadores.', 422, 'accounting_professional_missing')
    if office_id is None and accountant_id is None:
        conn.execute('DELETE FROM company_accounting_responsibility WHERE company_id=?', (company_id,))
    else:
        conn.execute("""INSERT INTO company_accounting_responsibility(company_id,office_company_id,accountant_id)
            VALUES(?,?,?) ON CONFLICT(company_id) DO UPDATE SET office_company_id=excluded.office_company_id,
            accountant_id=excluded.accountant_id""", (company_id, office_id, accountant_id))
    audit(conn, company_id, actor, 'update', 'accounting_responsibility', company_id,
          {'office_company_id': office_id, 'accountant_id': accountant_id})


def responsibility_snapshot(conn, company_id):
    row = conn.execute("""SELECT office_company_id,accountant_id FROM company_accounting_responsibility
        WHERE company_id=?""", (company_id,)).fetchone()
    default = defaults(conn)
    office_id = (row['office_company_id'] if row else None) or default['office_company_id']
    accountant_id = (row['accountant_id'] if row else None) or default['accountant_id']
    if not office_id and not accountant_id:
        return None
    office = conn.execute("""SELECT id, name, tax_id, address, number, district, postal_code, ibge, email, phone
        FROM companies WHERE id=?""", (office_id,)).fetchone() if office_id else None
    professional = conn.execute("""SELECT id,name,tax_id,active,data_json FROM shared_registrations
        WHERE kind='accountant' AND id=?""", (accountant_id,)).fetchone() if accountant_id else None
    accountant = None
    if professional:
        info = json.loads(professional['data_json'])
        keys = ('crc', 'crc_state', 'category', 'email', 'phone', 'ibge')
        accountant = {'id': professional['id'], 'name': professional['name'], 'cpf': professional['tax_id'],
                      'active': bool(professional['active']), **{key: info.get(key, '') for key in keys}}
    return {'office': dict(office) if office else None, 'accountant': accountant}


def register(app, db):
    def user(request):
        return request.state.session['user']

    def options(conn):
        return {'offices': office_directory(conn), 'defaults': defaults(conn), 'accountants': [
            {'id': row['id'], 'name': row['name'], 'active': bool(row['active']),
             'crc': json.loads(row['data_json']).get('crc', '')}
            for row in conn.execute("""SELECT id,name,active,data_json FROM shared_registrations
                WHERE kind='accountant' ORDER BY lower(name),id""")
        ]}

    @app.get('/api/accounting-offices')
    def listing(request: Request):
        with db.read(snapshot=True) as conn:
            require(conn, user(request)['id'], None, admin=True)
            return {'offices': office_directory(conn)}

    @app.put('/api/accounting-offices')
    def update(request: Request, payload: dict = Body(...)):
        actor = user(request)
        with db.transaction() as conn:
            require(conn, actor['id'], None, admin=True)
            return {'offices': save_directory(conn, payload, actor['username'])}

    @app.put('/api/accounting-offices/defaults')
    def update_defaults(request: Request, payload: dict = Body(...)):
        actor = user(request)
        with db.transaction() as conn:
            require(conn, actor['id'], None, admin=True)
            return {'defaults': save_defaults(conn, payload, actor['username'])}

    @app.get('/api/accounting-offices/options')
    def create_options(request: Request):
        with db.read(snapshot=True) as conn:
            require(conn, user(request)['id'], None, admin=True)
            return options(conn)

    @app.get('/api/companies/{cid}/accounting-responsibility-options')
    def edit_options(cid: int, request: Request):
        with db.read(snapshot=True) as conn:
            require(conn, user(request)['id'], cid, 'system.companies', 'edit')
            return options(conn)
