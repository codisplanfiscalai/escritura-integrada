"""Lossless company-scoped series formatting and stable document identity."""
import json
DEFAULT_DIGITS = 3
SETTINGS_KIND = 'fiscal_series_settings'
IDENTITY_FIELDS = ('direction','model','series','number','partner_tax_id','partner_name','issue_date')
VALUE_FIELDS = ('direction','number','series','model','partner_name','partner_tax_id','key','cfop','issue_date','posting_date','total_cents')

def numeric_series(value):
    return isinstance(value,str) and bool(value) and value.isascii() and value.isdigit()

def normalize_series(value,digits=DEFAULT_DIGITS):
    return value.zfill(digits) if numeric_series(value) else value

def canonical_series(value):
    return (value.lstrip('0') or '0') if numeric_series(value) else value

def settings(conn,cid):
    from .core import DomainError
    row=conn.execute('SELECT m.data_json,m.version FROM companies c LEFT JOIN masters m ON m.company_id=c.id AND m.kind=? AND m.code=? WHERE c.id=?',(SETTINGS_KIND,'default',cid)).fetchone()
    if row is None: raise DomainError('Empresa não encontrada.',404,'not_found')
    return {'digits':json.loads(row['data_json'])['digits'] if row['data_json'] is not None else DEFAULT_DIGITS,'version':row['version'] if row['version'] is not None else 0}

def presentation(document,digits):
    result=dict(document)
    result.setdefault('declared_series',result.get('series',''))
    result['series']=normalize_series(result.get('series',''),digits)
    return result

def business_key(document):
    from .core import digest
    if document.get('model') == 'NFSE' and document.get('key') and document.get('environment'):
        party = 'issuer' if document['direction'] == 'outgoing' else 'recipient'
        target = (document.get(party) or {}).get('tax_id')
        if target:
            return ':'.join(('nfse', document['environment'], target, document['direction'], document['key']))
    service = document.get('service_bookkeeping') or {}
    if document.get('model')=='NFSE' and service.get('manual') and not document.get('key'):
        return 'manual-nfse:'+digest([service['target'], document['direction'], document['issuer']['tax_id'],
            service['municipality'], document['issue_date'][:4],
            canonical_series(document['series']), canonical_series(document['number'])])
    if document.get('key'):return 'key:'+document['key']
    identity={k:document.get(k,'') for k in IDENTITY_FIELDS}
    identity['series']=canonical_series(identity['series'])
    return digest(identity)

def find_document(conn,cid,document,exclude_id=None):
    from .core import DomainError
    if document.get('model') == 'NFSE' and document.get('environment') and document.get('key'):
        # Legacy desktop and restored v1 archives can still carry the former key.
        party = 'issuer' if document['direction'] == 'outgoing' else 'recipient'
        found = [r for r in conn.execute("SELECT * FROM documents WHERE company_id=? AND model='NFSE' AND key=? AND direction=? AND id<>?",
                 (cid, document['key'], document['direction'], exclude_id or 0))
                 if json.loads(r['extra_json']).get('environment') == document['environment']
                 and json.loads(r['extra_json']).get(party, {}).get('tax_id') == document.get(party, {}).get('tax_id')]
        if not found:
            found = service_number_matches(conn,cid,document,exclude_id,manual_only=True)
    elif document.get('model')=='NFSE' and (document.get('service_bookkeeping') or {}).get('manual'):
        found = service_number_matches(conn,cid,document,exclude_id)
    elif document.get('key'):
        found=conn.execute('SELECT * FROM documents WHERE company_id=? AND business_key=? AND id<>?',(cid,'key:'+document['key'],exclude_id or 0)).fetchall()
    else:
        fields=[k for k in IDENTITY_FIELDS if k!='series']
        candidates=conn.execute("SELECT * FROM documents WHERE company_id=? AND key='' AND id<>? AND "+' AND '.join(k+'=?' for k in fields),(cid,exclude_id or 0,*(document.get(k,'') for k in fields)))
        found=[r for r in candidates if canonical_series(r['series'])==canonical_series(document.get('series',''))]
    if len(found)>1:raise DomainError('Há documentos com identidade equivalente após padronizar a série. Confira as duplicidades; nenhum registro foi mesclado.',409,'series_identity_conflict')
    return found[0] if found else None

def service_number_matches(conn,cid,document,exclude_id,manual_only=False):
    """Hold a matching XML or handwritten record when one side has no national key."""
    matches=[]
    party = 'issuer' if document['direction']=='outgoing' else 'recipient'
    target = document.get(party,{}).get('tax_id')
    issuer = document.get('issuer',{}).get('tax_id')
    if not target or not issuer:
        return matches
    service = document.get('service_bookkeeping') or {}
    for row in conn.execute("""SELECT * FROM documents WHERE company_id=? AND model='NFSE' AND direction=?
            AND ltrim(number,'0')=ltrim(?,'0') AND substr(issue_date,1,4)=? AND id<>?""",
            (cid,document['direction'],document['number'],document['issue_date'][:4],exclude_id or 0)):
        extra=json.loads(row['extra_json'])
        old=extra.get('service_bookkeeping') or {}
        if manual_only and (not old.get('manual') or row['key']):
            continue
        if extra.get('environment')!=document.get('environment'):
            continue
        if extra.get(party,{}).get('tax_id')!=target or extra.get('issuer',{}).get('tax_id')!=issuer:
            continue
        if old.get('municipality') and service.get('municipality') and old['municipality']!=service['municipality']:
            continue
        if row['series'] and document['series'] and canonical_series(row['series'])!=canonical_series(document['series']):
            continue
        matches.append(row)
    return matches


def payload_hash(values,taxes,items,extras=None,imported=False):
    from .core import digest,document_item_semantics
    fields={k:values[k] for k in VALUE_FIELDS};fields['series']=canonical_series(fields['series'])
    if (extras or {}).get('book_cancellation'):fields['book_cancellation']=extras['book_cancellation']
    return digest(fields|{'taxes':taxes,'items':document_item_semantics(items,imported)})

def stored_payload_hash(row):
    extras=json.loads(row['extra_json'])
    return payload_hash(row,json.loads(row['taxes_json']),json.loads(row['items_json']),extras,bool(row['source_hash'] and isinstance(extras.get('issuer'),dict)))
