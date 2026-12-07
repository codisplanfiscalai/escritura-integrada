"""Resolve an operation's destination without changing the user's workspace.

Filters are not credentials. Companies, establishments and permissions are always
resolved against the authenticated native user before reading or preparing work.
"""
from dataclasses import dataclass
import unicodedata

from .core import company_row
from .permissions import company_access, require
from ._assistant_vendor.argws_assistant.contracts import Fault
from ._assistant_vendor.argws_assistant.scope import MONTH_SCHEMA, month_range, select_months

MONTH = MONTH_SCHEMA
SCOPE = {'type': 'object', 'additionalProperties': False, 'properties': {
    'company': {'type': 'string', 'minLength': 1, 'maxLength': 160,
                'description': 'Empresa solicitada: código, CNPJ ou nome. O host resolve e verifica o acesso; omitir usa a ativa.'},
    'year': {'type': 'string', 'pattern': '^(19|20|21)[0-9]{2}$', 'description': 'Exercício completo, janeiro a dezembro, mesmo com mês ativo.'},
    'period': MONTH | {'description': 'Competência solicitada, inclusive fora do mês ou ano de navegação.'},
    'start': MONTH | {'description': 'Primeira competência do intervalo, inclusiva.'},
    'end': MONTH | {'description': 'Última competência do intervalo, inclusiva.'},
    'branch': {'type': 'string', 'pattern': '^[0-9A-Z]{14}$', 'description': 'CNPJ de estabelecimento autorizado da empresa.'},
}}


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold()) if not unicodedata.combining(c)).strip()


def months(start, end):
    return month_range(start, end)


@dataclass(frozen=True)
class Target:
    company: int
    name: str
    branch: str
    periods: tuple[str, ...]
    environment: str
    nfse_environment: str

    def public(self):
        return {'company': self.company, 'company_name': self.name, 'branch': self.branch,
                'periods': list(self.periods), 'environment': self.environment,
                'nfse_environment': self.nfse_environment}


def resolve(conn, context, args, permissions=()):
    from .service_register import establishments
    from .reception_configuration import preferences
    scope = (args or {}).get('scope', {})
    cid = int(context.business['company'])
    query = normalized(scope.get('company', ''))
    uid = int(context.principal)
    if query:
        # Do not reveal matches belonging to an inaccessible company.
        candidates = [dict(row) for row in conn.execute('SELECT id,code,name,trade_name,tax_id FROM companies ORDER BY id')
                      if company_access(conn, uid, row['id'])[0]]
        exact = [row for row in candidates if query in {str(row['id']), str(row['id']).zfill(4), str(row['code']).lstrip('0') or '0', normalized(row['code']), normalized(row.get('trade_name', '')),
                 normalized(row['name']), normalized(row['tax_id'])}]
        matches = exact or [row for row in candidates if query in normalized(row['name']) or query in normalized(row.get('trade_name', ''))]
        if len(matches) != 1:
            raise Fault('company_ambiguous' if matches else 'company_unavailable',
                        'Informe o nome completo ou código de uma empresa autorizada; o pedido não será executado em outra empresa.', 422)
        cid = matches[0]['id']
    require(conn, uid, cid)
    for permission in permissions:
        routine, action = permission.split(':')
        require(conn, uid, cid, routine, action)
    company = company_row(conn, cid)
    branch = scope.get('branch') or company['tax_id']
    if branch not in establishments(conn, cid):
        raise Fault('branch_unavailable', 'Estabelecimento não disponível nesta empresa.', 403)
    selected = select_months(context.business['period'],
                             {key: scope[key] for key in ('year', 'period', 'start', 'end') if key in scope})
    config = preferences(conn, cid)
    return Target(cid, company['name'], branch, selected, config['nfe_environment'], config['nfse_environment'])
