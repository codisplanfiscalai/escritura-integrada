"""Company-owned reception defaults and an opaque dispatch snapshot (no secrets)."""
import json
from .core import DomainError, company_row, digest

SETTINGS = 'reception-company-preferences-v1'
ENVIRONMENT_KEYS = {'nfe_distribution':'nfe_environment', 'nfse_adn':'nfse_environment'}

def preferences(conn, cid):
    row = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                       (cid, SETTINGS, 'defaults')).fetchone()
    return json.loads(row['result_json']) if row else {
        'version':0, 'nfe_environment':'homologation', 'nfse_environment':'restricted_production'}

def target_company(conn,cid,target=None):
    company=dict(company_row(conn,cid))
    if not target or target==company['tax_id']: return company
    row=conn.execute("SELECT tax_id,data_json FROM masters WHERE company_id=? AND kind='establishment' AND active=1 AND tax_id=?", (cid,target)).fetchone()
    if not row: raise DomainError('Estabelecimento fora da empresa ou inativo.',409,'reception_target')
    return dict(company,tax_id=row['tax_id'],state=json.loads(row['data_json']).get('state',''))

def configuration(conn, cid, provider, credentials,target=None):
    if provider not in ENVIRONMENT_KEYS:
        raise DomainError('Serviço inválido.')
    company = target_company(conn,cid,target)
    prefs = preferences(conn, cid)
    environment = prefs[ENVIRONMENT_KEYS[provider]]
    credential = credentials.revision(conn, cid) if hasattr(credentials, 'revision') else None
    state_row=conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                           (cid,'fiscal-reception-state-v1',provider+':'+environment+':'+company['tax_id'])).fetchone()
    adjustment=json.loads(state_row['result_json']).get('last_manual_adjustment') if state_row else None
    revision = digest({'manual_adjustment':adjustment,'company':cid, 'provider':provider, 'tax_id':company['tax_id'],
                       'state':company['state'], 'preferences':prefs, 'credential':credential})
    return {'environment':environment, 'revision':revision}

def require_configuration(conn, cid, provider, credentials, expected, environment=None,target=None):
    current = configuration(conn, cid, provider, credentials,target)
    if (not isinstance(expected, str) or current['revision'] != expected
            or environment is not None and current['environment'] != environment):
        raise DomainError('A configuração da empresa mudou. Atualize a tela e confirme uma nova consulta. Nenhuma consulta foi enviada.',
                          409, 'stale_reception_configuration')
    return current
