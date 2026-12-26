"""Index the original service XML. Fiscal movements remain in the standard document register."""
import base64
import json
import re
from collections import defaultdict

from .core import DomainError, audit, company_row, digest, now, pack, period, text
from .file_store import read_file, store_file
from .importers import ImportProblem, _xml_tree
from .nfse_import import NS, node, read_document, value

SOURCE = 'service-source-v2'
CLASSIFICATION = 'service-source-classification'
DECISION = 'service-version-selection'
CORRECTION = 'service-event-correction'
ENV = {'production': '1', 'restricted_production': '2'}


def establishments(conn, cid):
    rows = conn.execute("SELECT id,tax_id FROM masters WHERE company_id=? AND kind='establishment' AND active=1", (cid,))
    targets = {r['tax_id']: r['id'] for r in rows}
    targets.setdefault(company_row(conn,cid)['tax_id'], None)
    return targets


def records(conn, cid, scope):
    return {r['key']: json.loads(r['result_json']) for r in conn.execute(
        'SELECT key,result_json FROM operations WHERE company_id=? AND scope=? ORDER BY created_at,key', (cid,scope))}


def record(conn, cid, scope, key, data):
    conn.execute('''INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key) DO NOTHING''',
                 (cid,scope,key,digest(data),pack(data),now()))


def event_metadata(root):
    info = node(root, 'infEvento', True)
    req = node(info, 'pedRegEvento/infPedReg', True)
    kinds = [c.tag.split('}')[-1] for c in req if re.fullmatch(r'\{'+re.escape(NS)+r'\}e[0-9]{6}', c.tag)]
    key = value(req,'chNFSe',True)
    env = value(req,'tpAmb',True)
    seq = value(info,'nSeqEvento',True)
    if len(kinds)!=1 or not re.fullmatch('[0-9A-Z]{50}',key) or env not in ('1','2') or not re.fullmatch(r'[0-9]{1,3}',seq):
        raise ImportProblem('SERVICE_EVENT_INVALID','Evento com referência, sequência, tipo ou ambiente inválido.')
    code = kinds[0]
    replacement = value(req,code+'/chSubstituta') if code == 'e105102' else None
    if code == 'e105102' and (not re.fullmatch('[0-9A-Z]{50}',replacement or '') or replacement == key):
        raise ImportProblem('SERVICE_EVENT_REFERENCE','Evento de substituição sem chave substituta válida.')
    kind = {'e101101':'cancelled','e105102':'substituted','e305101':'cancelled','e105104':'cancelled'}.get(code,'event_review')
    return dict(access_key=key,environment=env,event_kind=kind,event_code=code,event_sequence=seq,
                replacement=replacement,event_date=value(info,'dhProc'),kind='event')


def describe(conn,cid,raw,name,competence,selected=None,transport_environment=None,transport_key=None):
    root = _xml_tree(raw)
    info = {'kind':'note','access_key':'','environment':ENV.get(transport_environment,''),
            'period':competence,'target':selected or '', 'direction':'review','number':'','problem':''}
    try:
        if root.tag == '{'+NS+'}evento':
            info['kind']='event'
            info.update(event_metadata(root))
        elif root.tag == '{'+NS+'}NFSe':
            national = node(root,'infNFSe',True)
            identity = national.get('Id','')
            if re.fullmatch(r'NFS[0-9A-Z]{50}',identity):
                info['access_key']=identity[3:]
            info['environment']=value(national,'DPS/infDPS/tpAmb') or info['environment']
            info['number']=value(national,'nNFSe') or ''
            options = {'service_establishment':selected}
            if transport_environment: options['reception_environment']=transport_environment
            parsed={'documents':[],'issues':[]}
            company=dict(company_row(conn,cid),service_targets=establishments(conn,cid),import_options=options)
            read_document(root,name,company,parsed,digest(raw))
            doc=parsed['documents'][0]
            info.update(direction=doc['direction'],target=doc['service_bookkeeping']['target'],
                        declared_competence=doc['declared_competence'],issue_date=doc['issue_date'],
                        issuer=doc['issuer'],recipient=doc['recipient'],partner=doc['partner_name'],
                        service=doc['service_bookkeeping'],total=doc['total'])
        else:
            raise ImportProblem('SERVICE_XML','Raiz de NFS-e ou evento nacional não reconhecida.')
        if transport_environment and ENV[transport_environment]!=info['environment']:
            raise ImportProblem('ENVIRONMENT_MISMATCH','Ambiente do XML diverge do recibo.')
        if transport_key and transport_key!=info['access_key']:
            raise ImportProblem('KEY_MISMATCH','Chave do XML diverge da chave do recibo.')
    except (ImportProblem,ValueError) as error:
        info['problem']=str(error)
        if not info['access_key'] and transport_key and re.fullmatch('[0-9A-Z]{50}',transport_key):
            info['access_key']=transport_key
        if info['kind']=='event':
            info['event_kind']='event_review'
    return info


def capture_source(db,conn,cid,raw,name,competence,actor,channel,reference,*,file_id=None,**context):
    sha=digest(raw)
    key=digest([channel,reference,sha])
    if conn.execute('SELECT 1 FROM operations WHERE company_id=? AND scope=? AND key=?',(cid,SOURCE,key)).fetchone():
        return 'ignored'
    data=describe(conn,cid,raw,name,competence,**context)
    if file_id is None:
        file_id=store_file(db,conn,cid,int(competence[:4]),'originals',name.split('!/')[-1],raw,actor)
    if channel != 'client' and data['kind']=='note' and not data['problem'] and data['environment'] in ('1','2'):
        from .assisted_store import BETA,PILOT,xml_file
        from .sql_support import has_table
        if has_table(conn,'rtc_files'):
            try:
                xml_file(conn,cid,BETA if data['environment']=='1' else PILOT,raw,actor,
                         'ADN' if channel=='adn' else 'arquivo',establishment=data['target'])
            except (ValueError,DomainError):
                data['assisted_pending']='Revise identificação, ambiente e totais de IBS/CBS no XML antes de vincular à Apuração Assistida.'
    if data['kind']=='note' and not data['problem']:
        from .assisted_originals import fiscal_fingerprint
        data['fiscal_fingerprint'] = fiscal_fingerprint(raw)
    record(conn,cid,SOURCE,key,dict(data,channel=channel,reference=reference,sha256=sha,file_id=file_id))
    return 'review' if data['problem'] else 'linked'


def classified_sources(conn,cid,environment=None,access_key=None):
    if access_key:
        from .sql_support import dialect
        predicate=dialect(conn,
            "json_extract(result_json,'$.environment')=? AND (json_extract(result_json,'$.access_key')=? OR json_extract(result_json,'$.service.substituted_key')=?)",
            "(result_json::jsonb ->> 'environment')=? AND ((result_json::jsonb ->> 'access_key')=? OR (result_json::jsonb #>> '{service,substituted_key}')=?)")
        sources={r['key']:json.loads(r['result_json']) for r in conn.execute(
            'SELECT key,result_json FROM operations WHERE company_id=? AND scope=? AND '+predicate,(cid,SOURCE,environment,access_key,access_key))}
    else:
        sources=records(conn,cid,SOURCE)
    for sid,decision in records(conn,cid,CLASSIFICATION).items():
        if sid in sources: sources[sid].update(decision['classification'])
    return sources


def classify_establishment(core,cid,uid,actor,payload):
    from .permissions import require
    from .fiscal_sales_accounting import ensure_sales_open
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.documents','edit')
        row=next((r for r in collect(core,conn,cid) if r['ref']==payload.get('ref')),None)
        if not row or row['direction']!='review' or row.get('situation')=='unlinked_event' or row['revision']!=payload.get('revision'):
            raise DomainError('Reabra a pendência de vínculo da nota.',409,'stale_version')
        if row['period']!=payload.get('period'): raise DomainError('Competência divergente.')
        ensure_sales_open(conn,cid,row['period'],'fiscal')
        target=payload.get('target')
        if target not in establishments(conn,cid): raise DomainError('Selecione um estabelecimento ativo da empresa.')
        reason=text(payload.get('reason'),'Justificativa',True,1000)
        originals=records(conn,cid,SOURCE)
        for item in row['sources']:
            sid=item['source_id'];s=originals[sid]
            if s.get('target') and s['target']!=target: raise DomainError('Estabelecimento divergente do recebimento.')
            info=describe(conn,cid,read_original(conn,cid,s),'original.xml',s['period'],selected=target)
            if info['problem'] or info.get('environment')!=s['environment'] or info.get('access_key')!=s['access_key']:
                raise DomainError(info['problem'] or 'Identidade fiscal divergente.')
            ensure_sales_open(conn,cid,info['declared_competence'][:7],'fiscal')
            decision=dict(classification=info,reason=reason,actor=actor)
            record(conn,cid,CLASSIFICATION,sid,decision)
            audit(conn,cid,actor,'classify-service',SOURCE,sid,dict(target=target,reason=reason))
        return {'direction':info['direction'],'target':target}


def fiscal_ref(env,key,target,role):
    return digest([env,key,target,role])


def read_original(conn,cid,source):
    row=read_file(conn,cid,source['file_id'])
    if digest(row['content'])!=source['sha256']:
        raise DomainError('Integridade do XML divergente. Confira o original.',409,'file_integrity')
    return row['content']


def service_versions(conn, cid, sources):
    """Return the first reliable copy and all hashes eligible for automatic booking."""
    if not sources:
        return {}, set()
    valid = [s for s in sources if not s.get('problem')] or sources
    ordered = sorted(valid, key=lambda s: (s['channel'] != 'adn', s['file_id']))
    hashes = {s['sha256'] for s in valid}
    if len(hashes) == 1:
        return ordered[0], hashes
    from .assisted_originals import fiscal_fingerprint
    forms = {}
    for source in valid:
        try:
            forms[source['sha256']] = source.get('fiscal_fingerprint') or fiscal_fingerprint(read_original(conn, cid, source))
        except (DomainError, ValueError):
            # A missing historical original requires review of this note only.
            return ordered[0], set()
    official = {forms[s['sha256']] for s in valid if s['channel']=='adn'}
    reliable = official or set(forms.values())
    eligible = {h for h in forms if forms[h] in reliable} if len(reliable)==1 else set()
    return ordered[0], eligible


def payments(conn,cid):
    return {r['document_id']:r['paid'] for r in conn.execute(
        '''SELECT t.document_id,SUM(s.amount_cents) paid FROM titles t
           JOIN settlements s ON s.company_id=t.company_id AND s.title_id=t.id
           JOIN documents d ON d.id=t.document_id AND d.company_id=t.company_id
           WHERE d.model='NFSE' AND t.company_id=? AND t.cancelled=0 AND s.reversed_at IS NULL
           GROUP BY t.document_id''',(cid,))}


def payment_status(net,paid):
    from .core import money
    if paid is None: return 'Pagamento sem comprovação. Nenhuma baixa gerada.'
    if net is None or money(net)!=paid: return 'Baixas vinculadas pendentes de conciliação com o líquido da nota.'
    return ''


def collect(core,conn,cid):
    grouped=defaultdict(list)
    events=defaultdict(list)
    for sid,s in classified_sources(conn,cid).items():
        s['source_id']=sid
        identity=(s['environment'],s['access_key'])
        if s['kind']=='event':
            events[identity].append(s)
            continue
        original=s.get('service',{}).get('substituted_key')
        if original and not s['problem']:
            events[(s['environment'],original)].append(dict(s,event_kind='substituted',replacement=s['access_key']))
        grouped[fiscal_ref(*identity,s['target'],s['direction']) if s['access_key'] else sid].append(s)
    booked={}
    for row in conn.execute("SELECT * FROM documents WHERE company_id=? AND model='NFSE' ORDER BY id",(cid,)):
        doc=core._document_values(row)
        party=doc.get('issuer' if doc['direction']=='outgoing' else 'recipient',{})
        ref=(fiscal_ref(doc.get('environment',''),doc['key'],party.get('tax_id',''),doc['direction'])
             if doc['key'] else 'document:'+str(doc['id']))
        booked[ref]=doc
        grouped.setdefault(ref,[])
    paid=payments(conn,cid)
    corrections=records(conn,cid,CORRECTION)
    choices=records(conn,cid,DECISION)
    results=[]
    linked_events=set()
    for ref,sources in grouped.items():
        doc=booked.get(ref,{})
        versions=sorted({s['sha256'] for s in sources})
        selection=choices.get(digest([ref,versions]),{})
        sha=selection.get('sha256') or doc.get('source_hash')
        preferred, eligible = service_versions(conn,cid,sources)
        s=next((s for s in sources if s['sha256']==sha),preferred)
        service={**s.get('service',{}),**doc.get('service_bookkeeping',{})}
        env=s.get('environment',doc.get('environment',''))
        key=s.get('access_key',doc.get('key',''))
        related=events.get((env,key),[]) if key else []
        linked_events.update(e['source_id'] for e in related if e['kind']=='event')
        situation='received'
        if related:
            kinds={e['event_kind'] for e in related}
            situation='substituted' if 'substituted' in kinds else 'cancelled' if 'cancelled' in kinds else 'event_review'
        issue=s.get('problem') or ''
        if len(versions)>1 and not selection and not eligible:
            issue='Existem versões diferentes. Confira os XMLs e registre a versão escolhida.'
        if related: issue='Evento vinculado. Confira o efeito fiscal e contábil da nota.'
        correction=corrections.get(str(doc.get('id')), {})
        if correction: issue=''
        disposition=doc.get('service_event_without_movement') or {}
        if disposition:
            previous=set(disposition.get('related_source_ids') or [e['source_id'] for e in disposition['events']])
            known_hashes={e['sha256'] for e in disposition['events']}
            new_evidence=[e for e in related if e['source_id'] not in previous and e['sha256'] not in known_hashes]
            issue='' if not new_evidence else 'Novo evento ou origem após o registro sem movimento; confira o histórico.'
        row=dict(ref=ref,access_key=key,environment=env,number=s.get('number',doc.get('number','')),series=doc.get('declared_series',doc.get('series','')),
                 direction=s.get('direction',doc.get('direction','review')),target=s.get('target',service.get('target','')),
                 period=doc.get('period') or (s.get('declared_competence') or s.get('period',''))[:7],
                 received_period=s.get('period'),posting_date=doc.get('posting_date'),issue_date=s.get('issue_date',doc.get('issue_date')),
                 declared_competence=s.get('declared_competence',doc.get('declared_competence')),
                 partner=s.get('partner',doc.get('partner_name','')),issuer=s.get('issuer',doc.get('issuer',{})),
                 recipient=s.get('recipient',doc.get('recipient',{})),service=service,source=s.get('source_id'),assisted_pending=None if disposition else s.get('assisted_pending'),
                 sources=[{k:x[k] for k in ('channel','reference','source_id','file_id','sha256')} for x in sources],
                 versions=versions,events=[{k:e.get(k) for k in ('source_id','event_kind','event_code','event_sequence','replacement','file_id','event_date')}
                          | {'eligible_without_movement':not e.get('problem') and e.get('event_kind') in ('cancelled','substituted')
                             and (not e.get('target') or e['target']==s.get('target',service.get('target','')))} for e in related],
                 situation=situation,problem=issue,document_id=doc.get('id'),version=doc.get('version'),
                 booking=doc.get('status','received'),journal_id=doc.get('journal_id'),correction=correction,
                 accounting='not_applicable' if disposition else 'reversed' if correction.get('reversal_id') else 'integrated' if doc.get('journal_id') else 'pending',
                 event_without_movement=disposition,
                 fiscal_values=doc.get('service_bookkeeping',{}).get('values',{}),manual=bool(doc.get('service_bookkeeping',{}).get('manual')))
        row['financial_pending']=payment_status(service.get('declared',{}).get('net'),paid.get(doc.get('id'))) if doc.get('status')=='booked' and not correction and not disposition else ''
        from .service_event_review import eligible as event_eligible
        row['can_register_without_movement']=event_eligible(row,s,eligible,selection,related)
        row['revision']=digest([ref,versions,selection,row['events'],row['version'],correction,disposition])
        results.append(row)
    for event_list in events.values():
        for e in event_list:
            if e['kind']=='event' and e['source_id'] not in linked_events:
                results.append(dict(ref=e['source_id'],source=e['source_id'],access_key=e['access_key'],environment=e['environment'],
                    number='',direction='review',target=e['target'],period=e['period'],service={},partner='',document_id=None,
                    situation='unlinked_event',booking='received',accounting='pending',sources=[e],versions=[e['sha256']],
                    events=[e],revision=e['sha256'],problem='Evento aguardando a nota original.'))
    return results


def choose_version(core,cid,uid,actor,payload):
    from .permissions import require
    from .fiscal_sales_accounting import ensure_sales_open
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.documents','edit')
        row=next((r for r in collect(core,conn,cid) if r['ref']==payload.get('ref')),None)
        if not row or row['period']!=payload.get('period') or payload.get('revision')!=row['revision']:
            raise DomainError('Acervo alterado. Atualize a conferência.',409,'stale_version')
        ensure_sales_open(conn,cid,row['period'],'fiscal')
        if row['document_id'] or payload.get('sha256') not in row['versions']:
            raise DomainError('A versão precisa pertencer a uma nota ainda sem escrituração.')
        data={'sha256':payload['sha256'],'reason':text(payload.get('reason'),'Justificativa',True,1000),'actor':actor}
        key=digest([row['ref'],row['versions']])
        previous=records(conn,cid,DECISION).get(key)
        if previous and previous['sha256']!=data['sha256']:
            raise DomainError('Há uma escolha registrada para estas versões. Confira o histórico.',409,'service_version_decided')
        record(conn,cid,DECISION,key,data)
        audit(conn,cid,actor,'select-version',DECISION,key,data)
        return data
