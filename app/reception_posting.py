"""Durable DF-e bookkeeping through the canonical fiscal import workflow."""
import base64
import json
import re
from datetime import date

from .core import DomainError, audit, digest, now, pack
from .importers import _xml_tree
from .permissions import require
from .reception_configuration import target_company
from .reception_metadata import NFE, classify_tree, text

SETTINGS = 'dfe-posting-settings'
PENDING = 'dfe-posting-pending'
RESULT = 'dfe-posting-result'
EVIDENCE = 'dfe-posting-evidence'
ACTOR = 'Escrituração automática DF-e'
PROVIDER = 'nfe_distribution'
KEY = re.compile('[0-9A-Z]{44}')


def row(conn, cid, scope, key):
    value = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                         (cid, scope, key)).fetchone()
    return json.loads(value[0]) if value else None


def write(conn, cid, scope, key, value):
    conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key)
                    DO UPDATE SET result_json=excluded.result_json""", (cid, scope, key, '', pack(value), now()))


def settings(conn, cid):
    return row(conn, cid, SETTINGS, PROVIDER) or {'enabled': False, 'version': 0, 'rules': [], 'client_enabled': False}


def authorize(conn, cid, uid):
    for routine, action in (('system.companies','edit'), ('fiscal.imports','read'),
                            ('fiscal.imports','import'), ('fiscal.imports','export'), ('fiscal.documents','create'), ('fiscal.documents','book')):
        require(conn, uid, cid, routine, action)


def save(db, cid, uid, actor, payload):
    if (set(payload)-{'nfstock_enabled'} != {'enabled', 'version', 'rules', 'client_enabled'}
            or type(payload.get('nfstock_enabled',False)) is not bool or type(payload['enabled']) is not bool or type(payload['client_enabled']) is not bool
            or type(payload['version']) is not int):
        raise DomainError('Informe o estado e a versão da configuração de escrituração DF-e.')
    rules = validate_rules(payload['rules'])
    if (payload['enabled'] or payload['client_enabled'] or payload.get('nfstock_enabled')) and not rules:
        raise DomainError('Cadastre ao menos uma regra fiscal para ativar a escrituração automática.')
    with db.transaction() as conn:
        authorize(conn, cid, uid)
        old = settings(conn, cid)
        if old['version'] != payload['version']:
            raise DomainError('A configuração mudou. Atualize o acervo e tente novamente.', 409, 'stale_version')
        updated = {'enabled': payload['enabled'], 'version': old['version'] + 1, 'uid': uid, 'rules': rules, 'client_enabled': payload['client_enabled']}
        updated['nfstock_enabled'] = payload.get('nfstock_enabled',old.get('nfstock_enabled',False))
        if updated['nfstock_enabled'] and not rules:
            raise DomainError('Cadastre uma regra para a escrituração do NF-Stock.')
        write(conn, cid, SETTINGS, PROVIDER, updated)
        audit(conn, cid, actor, 'configure', 'dfe-posting', cid, payload)
        return public(updated)


def public(config):
    return {key: config[key] for key in ('enabled', 'version', 'rules', 'client_enabled')} | {'nfstock_enabled':config.get('nfstock_enabled',False)}


def validate_rules(rules):
    from .fiscal_analytics import validate_fiscal_treatment
    if not isinstance(rules, list) or len(rules) > 50:
        raise DomainError('Informe até 50 regras de escrituração.')
    validated = []
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {'direction', 'cfop', 'classification', 'treatment'}:
            raise DomainError('Cada regra exige sentido, CFOP, CST/CSOSN e tratamento.')
        if (rule['direction'] not in ('incoming','outgoing') or not isinstance(rule['cfop'], str)
                or not re.fullmatch('[123567][0-9]{3}', rule['cfop'])
                or not isinstance(rule['classification'], str)
                or not re.fullmatch('[0-9]{2,3}', rule['classification'])):
            raise DomainError('Informe sentido, CFOP de quatro dígitos e CST/CSOSN de dois ou três dígitos.')
        prefixes = '123' if rule['direction'] == 'incoming' else '567'
        if rule['cfop'][0] not in prefixes:
            raise DomainError('O sentido da regra precisa corresponder ao CFOP de escrituração.')
        treatment = validate_fiscal_treatment(rule['treatment'])
        if treatment['book_mode'] != 'other_excluding_ipi':
            raise DomainError('Selecione um tratamento com todos os campos do livro fiscal definidos.')
        validated.append(rule | {'treatment': treatment})
    return validated


def resolve_treatment(rules, doc):
    treatments = []
    for line in doc['posting_lines']:
        code = line['csosn'] or line['cst_icms']
        matches = [r['treatment'] for r in rules if r['direction'] == doc['direction']
                   and r['cfop'] == line['cfop'] and r['classification'] == code
                   and r['treatment']['valid_from'] <= doc['posting_date'] <= (r['treatment']['valid_to'] or '9999-12-31')]
        if len(matches) != 1:
            raise DomainError(f"Confira o tratamento fiscal de CFOP {line['cfop']} e CST/CSOSN {code or 'ausente'}.", 409)
        treatments.append(matches[0])
    if not treatments or any(rule != treatments[0] for rule in treatments):
        raise DomainError('O documento exige tratamento fiscal diferente entre itens. Confira o lote.', 409)
    return treatments[0]


def evidence(xml, kind):
    if kind == 'full_xml':
        document = xml.find(f'{{{NFE}}}NFe/{{{NFE}}}infNFe')
        key = document.get('Id', '').removeprefix('NFe') if document is not None else ''
    elif kind == 'event':
        prefix = 'retEvento/infEvento/'
        key = text(xml, prefix + 'chNFe', NFE)
        if (text(xml, prefix + 'tpEvento', NFE) not in {'110111', '110112'}
                or text(xml, prefix + 'cStat', NFE) != '135' or text(xml, prefix + 'tpAmb', NFE) != '1'
                or not text(xml, prefix + 'nProt', NFE)):
            return ''
    else:
        return ''
    return key if KEY.fullmatch(key) else ''


def enqueue(conn, cid, key, receipt):
    if receipt['provider'] != PROVIDER or receipt['environment'] != 'production':
        return
    config = settings(conn, cid)
    for item in receipt['entries']:
        access_key = item.get('posting_evidence')
        if access_key:
            old = row(conn, cid, EVIDENCE, access_key) or {}
            if item['kind'] == 'event':
                old['cancelled'] = True
            else:
                previous = old.setdefault('sha', item['sha256'])
                old['conflict'] = old.get('conflict', False) or previous != item['sha256']
            write(conn, cid, EVIDENCE, access_key, old)
        if config['enabled'] and item['kind'] == 'full_xml':
            ref = key + ':' + item['nsu']
            write(conn, cid, PENDING, ref, {'version': config['version'], 'receipt_key': key,
                  'nsu': item['nsu'], 'target': receipt['target_tax_id'], 'attempts': 0})


def client_reference(protocol, position):
    return f'client:{protocol}:{position}'


def enqueue_client(conn, batch, position, raw):
    cid, protocol = batch['company_id'], batch['protocol']
    config = settings(conn, cid)
    source = 'nfstock_enabled' if batch['origin']=='NF-Stock' else 'client_enabled'
    if not config.get(source,False):
        return
    root = _xml_tree(raw)
    if text(root, 'NFe/infNFe/ide/mod', NFE) not in ('55','65') or text(root, 'NFe/infNFe/ide/tpAmb', NFE) != '1':
        return
    key = client_reference(protocol, position)
    if not row(conn, cid, RESULT, key) and not row(conn, cid, PENDING, key):
        write(conn, cid, PENDING, key, {'version': config['version'], 'client': True, 'source_setting':source, 'receipt_key': protocol,
              'nsu': position, 'target': batch['establishment'], 'attempts': 0})


def job_status(conn, cid, reference):
    result = row(conn, cid, RESULT, reference)
    return result if result else {'status': 'pending'} if row(conn, cid, PENDING, reference) else {}


def active(conn, cid, job):
    config = settings(conn, cid)
    if not config.get(job.get('source_setting','client_enabled') if job.get('client') else 'enabled',False) or config['version'] != job['version']:
        raise DomainError('A configuração de escrituração automática mudou. Confira o XML manualmente.', 409)
    authorize(conn, cid, config['uid'])
    target = target_company(conn, cid, job['target'])
    if target['state'] != target_company(conn, cid)['state']:
        raise DomainError('Estabelecimento em outra UF exige conferência das regras de escrituração.', 409)
    return config['uid']


def check_evidence(conn, cid, key, sha):
    indexed = row(conn, cid, EVIDENCE, key) or {}
    if indexed.get('cancelled'):
        raise DomainError('Cancelamento recebido. Confira a situação fiscal do documento.', 409)
    rows=conn.execute("""SELECT f.id,f.hash,f.origin,r.role FROM rtc_rows r
        JOIN rtc_files f ON f.id=r.file_id WHERE f.company_id=? AND f.env='beta-producao'
        AND f.kind='xml' AND r.doc=?""",(cid,key)).fetchall()
    if any(r['role']=='cancelamento' for r in rows):
        raise DomainError('Cancelamento recebido. Confira a situação fiscal do documento.',409)
    copies={r['hash']:r['id'] for r in rows if r['role'] in ('emitido','recebido')}
    if indexed.get('conflict') and len({r['hash'] for r in rows if r['origin']=='recepção'})<2:
        raise DomainError('Há mais de uma versão na recepção. Confira os originais.',409)
    if set(copies)-{sha}:
        from .assisted_originals import fiscal_fingerprint
        forms={}
        for h, fid in copies.items():
            raw=bytes(conn.execute('SELECT raw FROM rtc_files WHERE id=?',(fid,)).fetchone()[0])
            if digest(raw)!=h:
                raise DomainError('Integridade do XML divergente.',409)
            forms[h]=fiscal_fingerprint(raw)
        official={forms[r['hash']] for r in rows if r['origin']=='recepção' and r['hash'] in forms}
        reference=official or set(forms.values())
        if len(reference)!=1 or forms.get(sha) not in reference:
            raise DomainError('Há mais de uma versão com conteúdo fiscal diferente. Confira os originais.',409)


def existing_document(conn, cid, key, direction, target):
    for document in conn.execute("""SELECT id,status,extra_json,period FROM documents
        WHERE company_id=? AND model IN ('55','65') AND key=? AND direction=?
        ORDER BY CASE WHEN status='booked' THEN 0 ELSE 1 END,id""", (cid,key,direction)):
        extra = json.loads(document['extra_json'])
        role = 'recipient' if direction == 'incoming' else 'issuer'
        if extra.get('environment') != '2' and extra.get(role, {}).get('tax_id') in {None, '', target}:
            return document
    return None


def original(core, reception, cid, uid, job, *, layout='nfeProc'):
    if not job.get('client'):
        return reception.document(cid, job['receipt_key'], job['nsu'], uid)
    with core.db.read(snapshot=True) as conn:
        stored = conn.execute('''SELECT f.raw,f.sha FROM intake_files f JOIN intake_batches b ON b.protocol=f.protocol
          WHERE b.company_id=? AND b.establishment=? AND b.env IN ('beta-producao','documental')
          AND b.protocol=? AND f.position=? AND f.state='disponivel' AND f.layout=? ''',
          (cid, job['target'], job['receipt_key'], job['nsu'], layout)).fetchone()
        if not stored or digest(bytes(stored['raw'])) != stored['sha']:
            raise DomainError('Original da integração indisponível. Confira o protocolo.', 409)
        return {'kind': 'full_xml', 'sha256': stored['sha']}, bytes(stored['raw'])


def post(core, reception, cid, job):
    with core.db.read(snapshot=True) as conn:
        uid = active(conn, cid, job)
        rules = settings(conn, cid)['rules']
    entry, xml = original(core, reception, cid, uid, job)
    root = _xml_tree(xml)
    meta = classify_tree(root, PROVIDER, job['target'])
    key = meta.get('xml_access_key', '')
    if entry['kind'] != 'full_xml' or not key or meta['direction'] not in {'received', 'issued'}:
        raise DomainError('A nota completa precisa corresponder a um único sentido fiscal deste estabelecimento.', 409)
    protocol = 'protNFe/infProt/'
    if (text(root, protocol + 'cStat', NFE) not in {'100', '150'}
            or text(root, protocol + 'tpAmb', NFE) != '1'
            or text(root, protocol + 'chNFe', NFE) != key or not text(root, protocol + 'nProt', NFE)):
        raise DomainError('O XML precisa conter protocolo de autorização compatível em produção.', 409)
    direction = 'incoming' if meta['direction'] == 'received' else 'outgoing'

    def guard(conn):
        active(conn, cid, job)
        check_evidence(conn, cid, key, entry['sha256'])
        return existing_document(conn, cid, key, direction, job['target'])

    with core.db.read(snapshot=True) as conn:
        old = guard(conn)
        if old:
            return {'status': 'existing' if old['status'] == 'booked' else 'review',
                    'document_id': old['id'], 'reason': 'Registro fiscal da mesma chave já existente.'}

    # Do not use the date of the SEFAZ consultation as the date of an operation.
    ide = 'NFe/infNFe/ide/'
    day = (text(root, ide + 'dhSaiEnt', NFE) or text(root, ide + 'dSaiEnt', NFE)) if direction == 'incoming' else meta['issue_date']
    try:
        day = date.fromisoformat(day[:10]).isoformat()
        if day < date.fromisoformat(meta['issue_date'][:10]).isoformat():
            raise ValueError()
    except ValueError:
        raise DomainError('Confira a data de entrada/saída do XML e informe a data de escrituração no lote.', 409) from None

    from .reception import ensure_reception_open
    with core.db.read(snapshot=True) as conn:
        ensure_reception_open(conn, cid, day)
    batch = core.preview_import(cid, {'filename': 'dfe-' + entry['sha256'] + '.xml',
        'period': day[:7], 'content_base64': base64.b64encode(xml).decode(),
        'options': {'posting_date': day, 'reception_provider': PROVIDER, 'reception_environment': 'production'}},
        ACTOR, service_origin=None, intake_options={'intake_establishment': job['target']})
    if not batch['can_confirm'] or len(batch['documents']) != 1:
        raise DomainError('O XML precisa de revisão em Importações fiscais.', 409)
    parsed = batch['documents'][0]
    if (parsed['direction'], parsed['key'], parsed.get('source_hash'), parsed['posting_date']) != (direction, key, entry['sha256'], day):
        raise DomainError('Confira identidade, sentido e data de escrituração do lote fiscal.', 409)
    prepared = core.fiscal_posting_preview(cid, batch['id'], {})
    info = prepared['documents'][0]['import_posting']
    if not info['eligible']:
        raise DomainError(info['reason'], 409)
    treatment = resolve_treatment(rules, prepared['documents'][0])
    overrides = {'documents:0': {'fiscal_treatment': treatment}}
    prepared = core.fiscal_posting_preview(cid, batch['id'], {'document_overrides': overrides})
    if not prepared['documents'][0]['import_posting']['eligible'] or prepared['documents'][0]['import_posting']['posting_pending']:
        raise DomainError('Tributação do livro fiscal pendente. Confira CFOP, CST e tratamento no lote.', 409)

    def confirm_guard(conn):
        ensure_reception_open(conn, cid, day)
        return guard(conn)

    channel = 'integração do cliente' if job.get('client') else 'DF-e'
    result = core.confirm_import(cid, batch['id'], {'preview_hash': batch['preview_hash'],
        'posting_hash': prepared['posting_hash'], 'posting_mode': 'book', 'document_overrides': overrides,
        'posting_reason': f"{channel}: recibo {job['receipt_key']}, NSU {job['nsu']}. Regras fiscais da empresa."},
        ACTOR, reception_guard=confirm_guard)
    if result.get('reception_existing'):
        return result['reception_existing']
    return {'status': 'booked' if result['documents_booked'] else 'review',
            'document_id': result['document_ids'][0] if result['document_ids'] else None,
            'reason': '' if result['documents_booked'] else 'Já existe um registro fiscal para conferência.'}


def run_one(core, reception):
    with core.db.read() as conn:
        pending = conn.execute('SELECT company_id,key,result_json FROM operations WHERE scope=? ORDER BY created_at,key LIMIT 1',
                               (PENDING,)).fetchone()
    if not pending:
        return False
    cid, key, raw = (pending[name] for name in ("company_id", "key", "result_json"))
    job = json.loads(raw)
    try:
        if job.get('provider') == 'nfse_adn':
            from .adn_posting import post as post_service
            result = post_service(core, reception, cid, job)
        else:
            result = post(core, reception, cid, job)
    except DomainError as exc:
        result = {'status': 'review', 'reason': exc.detail} if exc.status < 500 else None
    except Exception:
        # Do not persist driver or credential details. Retry after other receipts.
        result = None
    with core.db.transaction() as conn:
        if row(conn, cid, PENDING, key) != job:
            return True
        if result is None and job['attempts'] < 2:
            job['attempts'] += 1
            conn.execute('UPDATE operations SET result_json=?,created_at=? WHERE company_id=? AND scope=? AND key=?',
                         (pack(job), now(), cid, PENDING, key))
        else:
            result = result or {'status': 'review', 'reason': 'Falha ao processar o XML. Confira o original e prepare um lote manual.'}
            write(conn, cid, RESULT, key, result)
            conn.execute('DELETE FROM operations WHERE company_id=? AND scope=? AND key=?', (cid, PENDING, key))
    return True
