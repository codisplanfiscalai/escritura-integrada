"""Book eligible NFS-e in the existing service ledger from the reception queue."""
import base64
import json

from .core import DomainError, audit, iso_date
from .reception import ensure_reception_open
from .reception_configuration import target_company
from .reception_posting import PENDING, RESULT, authorize, client_reference, row, write
from .service_register import describe

PROVIDER = 'nfse_adn'
SCOPE = 'adn-posting-settings'
ACTOR = 'Escrituração automática NFS-e'
DIRECTIONS = ('outgoing', 'incoming')


def settings(conn, cid):
    return row(conn, cid, SCOPE, PROVIDER) or {
        'version': 0, 'outgoing': False, 'incoming': False, 'client_enabled': False,
    }


def public(config):
    return {name: config[name] for name in ('version', *DIRECTIONS, 'client_enabled')} | {'nfstock_enabled':config.get('nfstock_enabled',False)}


def save(core, cid, uid, actor, payload):
    flags = (*DIRECTIONS, 'client_enabled')
    if set(payload)-{'nfstock_enabled'} != {'version', *flags} or type(payload.get('nfstock_enabled', False)) is not bool or type(payload['version']) is not int or any(
        type(payload[name]) is not bool for name in flags
    ):
        raise DomainError('Informe os livros de serviços, a origem e a versão da configuração.')
    with core.db.transaction() as conn:
        authorize(conn, cid, uid)
        old = settings(conn, cid)
        if old['version'] != payload['version']:
            raise DomainError('A configuração mudou. Atualize o acervo e tente novamente.', 409, 'stale_version')
        updated = {name: payload[name] for name in flags} | {'nfstock_enabled':payload.get('nfstock_enabled',old.get('nfstock_enabled',False))} | {'version': old['version'] + 1, 'uid': uid}
        write(conn, cid, SCOPE, PROVIDER, updated)
        audit(conn, cid, actor, 'configure', 'adn-posting', cid, public(updated))
        return public(updated)


def enqueue(conn, cid, receipt_key, nsu, target, *, client=False, nfstock=False):
    config = settings(conn, cid)
    if not any(config[name] for name in DIRECTIONS) or client and not config.get('nfstock_enabled' if nfstock else 'client_enabled',False):
        return
    reference = client_reference(receipt_key, nsu) if client else f'{receipt_key}:{nsu}'
    if not row(conn, cid, RESULT, reference) and not row(conn, cid, PENDING, reference):
        write(conn, cid, PENDING, reference, {
            'version': config['version'], 'provider': PROVIDER, 'receipt_key': receipt_key,
            'nsu': nsu, 'target': target, 'attempts': 0, 'client': client,
        })


def active(conn, cid, job):
    config = settings(conn, cid)
    if config['version'] != job['version']:
        raise DomainError('A configuração de escrituração NFS-e mudou. Confira a nota no livro de serviços.', 409)
    authorize(conn, cid, config['uid'])
    target_company(conn, cid, job['target'])
    return config


def existing_document(conn, cid, key, direction, target, environment='1'):
    business_key = ':'.join(('nfse', environment, target, direction, key))
    exact = conn.execute('''SELECT id,status,period FROM documents
        WHERE company_id=? AND model='NFSE' AND business_key=?''', (cid,business_key)).fetchone()
    if exact:
        return exact
    # Existing books can predate the scoped business key.
    party = 'issuer' if direction == 'outgoing' else 'recipient'
    for old in conn.execute('''SELECT id,status,period,extra_json FROM documents
        WHERE company_id=? AND model='NFSE' AND key=? AND direction=? ORDER BY id''', (cid,key,direction)):
        extra = json.loads(old['extra_json'])
        if extra.get('environment') == environment and extra.get(party, {}).get('tax_id') == target:
            return old
    return None


def post(core, reception, cid, job):
    from .reception_posting import original
    with core.db.read(snapshot=True) as conn:
        config = active(conn, cid, job)
    entry, xml = original(core, reception, cid, config['uid'], job, layout='NFSe')
    if not job['client']:
        receipt = reception.receipt(cid, job['receipt_key'], config['uid'])
        if (receipt.get('provider'), receipt.get('environment'), receipt.get('target_tax_id')) != (
                PROVIDER, 'production', job['target']):
            raise DomainError('Recibo fora do ambiente ou do estabelecimento de escrituração.', 409)
    with core.db.read(snapshot=True) as conn:
        source = describe(conn, cid, xml, 'nfse.xml', '', selected=job['target'],
                          transport_environment='production', transport_key=entry.get('access_key'))
        if source['problem'] or source['kind'] != 'note' or source['direction'] not in DIRECTIONS:
            raise DomainError(source['problem'] or 'Confira o XML e o papel do estabelecimento.', 409)
        direction, key = source['direction'], source['access_key']
        if not config[direction]:
            return {'status': 'review', 'reason': 'Escrituração automática desativada para este livro de serviços.'}
        previous = existing_document(conn, cid, key, direction, job['target'])
        if previous:
            return {'status': 'existing' if previous['status'] == 'booked' else 'review',
                    'document_id': previous['id'], 'reason': 'Registro de serviço já existente para esta chave e papel.'}
        day = iso_date(source['declared_competence'], 'Competência declarada no XML')
        ensure_reception_open(conn, cid, day)

    sha = entry['sha256']
    batch = core.preview_import(cid, {'filename': 'servico-' + sha + '.xml', 'period': day[:7],
        'content_base64': base64.b64encode(xml).decode(),
        'options': {'posting_date': day, 'service_establishment': job['target'],
                    'reception_provider': PROVIDER, 'reception_environment': 'production'}},
        ACTOR, service_origin=None)
    if not batch['can_confirm'] or len(batch['documents']) != 1:
        raise DomainError('XML exige conferência no livro de serviços.', 409)
    doc = batch['documents'][0]
    if (doc['direction'], doc['key'], doc['source_hash'], doc['posting_date']) != (direction, key, sha, day):
        raise DomainError('Confira o papel, a chave e a competência da nota no livro de serviços.', 409)
    prepared = core.fiscal_posting_preview(cid, batch['id'], {})
    policy = prepared['documents'][0]['import_posting']
    if not policy['eligible'] or policy['posting_pending']:
        raise DomainError(policy['reason'] if not policy['eligible'] else 'Parametrização de serviços pendente.', 409)

    def guard(conn):
        active(conn, cid, job)
        ensure_reception_open(conn, cid, day)
        return existing_document(conn, cid, key, direction, job['target'])

    channel = 'Integração do cliente' if job['client'] else 'ADN'
    result = core.confirm_import(cid, batch['id'], {'preview_hash': batch['preview_hash'],
        'posting_hash': prepared['posting_hash'], 'posting_mode': 'book', 'selected': ['documents:0'],
        'posting_reason': f"{channel}: protocolo {job['receipt_key']}, item {job['nsu']}. Perfil de serviços vigente."},
        ACTOR, reception_guard=guard)
    if result.get('reception_existing'):
        return result['reception_existing']
    return {'status': 'booked' if result['documents_booked'] else 'review',
            'document_id': next(iter(result['document_ids']), None)}
