"""Review and confirm the canonical import, one independent result per national invoice."""
import base64

from .core import DomainError, digest, iso_date, money, pack, period, text, audit
from .permissions import require
from .fiscal_sales_accounting import ensure_sales_open
from .service_register import (collect, classified_sources, records, SOURCE, DECISION, fiscal_ref, read_original,
                               establishments, record, service_versions)


def assert_bookable(conn,cid,doc):
    ensure_sales_open(conn,cid,doc['period'],'fiscal')
    if doc.get('environment')!='1':
        raise DomainError('Documento sem ambiente de produção confirmado.',409,'service_environment')
    role=doc['direction']
    party=doc.get('issuer' if role=='outgoing' else 'recipient',{})
    target=party.get('tax_id')
    if target not in establishments(conn,cid):
        raise DomainError('Vínculo com o estabelecimento pendente.',409,'service_role')
    if not doc['key']:
        return
    copies=[]
    for source in classified_sources(conn,cid,doc.get('environment'),doc['key']).values():
        if source['environment']!=doc.get('environment'): continue
        if source.get('service',{}).get('substituted_key')==doc['key'] or source['kind']=='event' and source['access_key']==doc['key']:
            raise DomainError('Há evento ou substituição relacionado à NFS-e.',409,'service_event_review_required')
        if source['access_key']==doc['key'] and source['kind']=='note' and source.get('target')==target:
            if source.get('problem') and source['sha256']==doc.get('source_hash'):
                raise DomainError(source['problem'],409,'service_source_review')
            copies.append(source)
    versions={s['sha256'] for s in copies}
    if len(versions)>1:
        ref=fiscal_ref(doc['environment'],doc['key'],target,role)
        approved=records(conn,cid,DECISION).get(digest([ref,sorted(versions)]),{})
        eligible = {approved['sha256']} if approved else service_versions(conn,cid,copies)[1]
        if doc.get('source_hash') not in eligible:
            raise DomainError('Confira as versões e justifique a escolha do XML.',409,'service_version_review')


def filtered(rows,competence,params):
    def match(r):
        if r['period']!=competence: return False
        if params.get('registration')=='registered' and not r['document_id']: return False
        if params.get('registration')=='reception' and r['document_id']: return False
        for key in ('target','direction','situation','booking','accounting'):
            if params.get(key) and params[key]!=r.get(key): return False
        if params.get('municipality') and params['municipality']!=r.get('service',{}).get('municipality'): return False
        if params.get('partner'):
            searchable = ' '.join(str(value or '') for value in (r.get('partner'),r.get('number'),r.get('access_key'),
                r.get('issuer',{}).get('tax_id'),r.get('recipient',{}).get('tax_id')))
            if params['partner'].casefold().strip() not in searchable.casefold():
                return False
        if params.get('retention'):
            v=r.get('service',{}).get('declared',{}).get(params['retention'])
            if v is None or not money(v): return False
        return True
    return [r for r in rows if match(r)]


def review(core,cid,uid,params):
    with core.db.read(snapshot=True) as conn:
        require(conn,uid,cid,'fiscal.documents','read')
        rows=filtered(collect(core,conn,cid),period(params.get('period')),params)
        return {'rows':rows,'establishments':list(establishments(conn,cid))}


def apply_books(core,cid,uid,actor,body):
    day=iso_date(body.get('posting_date'))
    competence=period(body.get('period'))
    if day[:7]!=competence: raise DomainError('Data fora da competência selecionada.')
    with core.db.read(snapshot=True) as conn:
        require(conn,uid,cid,'fiscal.documents','book')
        ensure_sales_open(conn,cid,competence,'fiscal')
        all_rows=collect(core,conn,cid)
        if 'selection' in body:
            selection=body['selection']
            if not isinstance(selection,dict) or not selection: raise DomainError('Selecione as notas conferidas.')
            rows=[r for r in all_rows if r['ref'] in selection]
            if len(rows)!=len(selection): raise DomainError('Seleção alterada. Reabra a conferência.',409,'stale_version')
        else:
            params=body.get('filters',{})
            if not isinstance(params,dict) or params.get('direction') not in ('incoming','outgoing'):
                raise DomainError('Informe a operação do lote por competência.')
            rows=filtered(all_rows,competence,params)
            selection=body.get('reviewed')
            if selection!={r['ref']:r['revision'] for r in rows}:
                raise DomainError('Seleção da competência alterada. Confira os documentos.',409,'stale_version')
        refs=records(conn,cid,SOURCE)
    results=[]
    for row in rows:
        item={'ref':row['ref'],'number':row['number']}
        try:
            if row['revision']!=selection[row['ref']]:
                raise DomainError('Origem alterada. Confira novamente.',409,'stale_version')
            if row['problem']: raise DomainError(row['problem'])
            if row['booking']=='booked':
                item.update(result='ignored',document_id=row['document_id'])
            elif row['document_id']:
                with core.db.transaction() as conn:
                    require(conn,uid,cid,'fiscal.documents','book')
                    doc=core._document(conn,cid,row['document_id'])
                    if doc['period']!=competence: raise DomainError('Escriture o registro na competência correspondente.')
                    if doc['status']=='pending' and not row.get('manual'):
                        require(conn,uid,cid,'fiscal.documents','edit')
                        conn.execute("UPDATE documents SET status='reviewed',reviewed_by=?,review_reason=? WHERE company_id=? AND id=?",
                                     (actor,'Revisão expressa no livro de serviços',cid,doc['id']))
                    booked=core._book_document(conn,cid,doc['id'],{'version':row['version'],
                            'reason':body.get('reason') or 'Confirmação do livro de serviços'},actor)
                    item.update(result='booked',document_id=booked['document']['id'])
            else:
                with core.db.read() as conn:
                    require(conn,uid,cid,'fiscal.imports','import')
                    raw=read_original(conn,cid,refs[row['source']])
                batch=core.preview_import(cid,{'period':competence,'filename':'servico-'+digest(raw)+'.xml',
                    'options':{'posting_date':day,'service_establishment':row['target']},
                    'content_base64':base64.b64encode(raw).decode()},actor,service_origin=None)
                preview=core.fiscal_posting_preview(cid,batch['id'],{})
                if not preview['documents']: raise DomainError('XML ou vínculo pendente de revisão.')
                posted=core.confirm_import(cid,batch['id'],{'preview_hash':batch['preview_hash'],'posting_mode':'book',
                    'posting_hash':preview['posting_hash'],'selected':['documents:0']},actor)
                item.update(result='booked' if posted['documents_booked'] and not posted.get('duplicate') else 'ignored',
                            document_id=posted['document_ids'][0])
        except DomainError as err:
            item.update(result='review',reason=err.detail,code=err.code)
        results.append(item)
    return {'results':results}


def adjustment(core,cid,uid,actor,body):
    from .service_profiles import resolve
    from .service_bookkeeping import apply
    from .tax_ledger import ensure_unfinalized
    from .core import check_version
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.documents','edit')
        doc=core._document(conn,cid,body.get('document_id'))
        check_version(doc,body)
        if doc['period']!=body.get('period'): raise DomainError('Competência divergente.')
        ensure_sales_open(conn,cid,doc['period'],'fiscal')
        ensure_unfinalized(conn,cid,doc['period'])
        if doc['model']!='NFSE' or doc['journal_id'] or doc.get('service_event_without_movement'):
            raise DomainError('Ajuste disponível para serviço antes da integração contábil.')
        reason=text(body.get('reason'),'Justificativa',True,1000)
        field=body.get('field')
        if field not in ('base','iss','iss_withheld','accounting'): raise DomainError('Campo de escrituração inválido.')
        from .core import decimal_text
        new=decimal_text(money(body.get('value'),'Valor ajustado'))
        service=doc['service_bookkeeping']
        before=service.get('adjustments',{}).get(field)
        service.setdefault('adjustments',{})[field]=dict(value=new,reason=reason,actor=actor)
        if doc['status']=='booked':
            require(conn,uid,cid,'fiscal.documents','book')
            apply(doc,service['profile'])
        import json
        extra=json.loads(conn.execute('SELECT extra_json FROM documents WHERE company_id=? AND id=?',(cid,doc['id'])).fetchone()[0])
        extra['service_bookkeeping']=doc['service_bookkeeping']
        conn.execute('UPDATE documents SET extra_json=?,version=version+1 WHERE company_id=? AND id=?',(pack(extra),cid,doc['id']))
        audit(conn,cid,actor,'adjust-service','document',doc['id'],dict(field=field,before=before,value=new,reason=reason))
        return core._document(conn,cid,doc['id'])
