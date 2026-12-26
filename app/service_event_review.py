"""Confirmação local de NFS-e cancelada/substituída antes da escrituração.

O original e seus valores declarados permanecem evidência; não cria débito,
crédito, título ou estorno de movimento que nunca existiu.
"""
import json
from .core import DomainError, audit, digest, iso_date, pack, period, text
from .permissions import require
from .fiscal_sales_accounting import ensure_sales_open
from .service_register import SOURCE, collect, read_original, records, establishments


def usable_events(related, target):
    return [e for e in related if not e.get('problem') and
            e.get('event_kind') in ('cancelled','substituted') and
            (not e.get('target') or e['target']==target)]


def eligible(row, selected, eligible_hashes, selection, related):
    """Only a confirmed local identity and a compatible event, not a guess."""
    if row['environment']!='1' or row['direction'] not in ('incoming','outgoing') or not row['target']:
        return False
    if row['booking'] not in ('received','pending','reviewed') or row['journal_id'] or row.get('event_without_movement'):
        return False
    if not selected or selected.get('problem') or not selected.get('source_id'):
        return False
    if len(row['versions'])>1 and not (selection or selected['sha256'] in eligible_hashes):
        return False
    evidence=usable_events(related,row['target'])
    substitutions={e.get('replacement') for e in evidence if e['event_kind']=='substituted'}
    return bool(evidence) and len(substitutions)<=1


def register(core,cid,uid,actor,body):
    """One explicitly reviewed row, in a single local transaction."""
    if not isinstance(body,dict) or set(body)!={'period','ref','revision','posting_date','reason'}:
        raise DomainError('Informe a nota, revisão, competência, data e motivo do registro sem movimento.')
    competence=period(body['period'])
    day=iso_date(body['posting_date'],'Escrituração')
    reason=text(body['reason'],'Motivo do registro do evento',True,1000)
    if day[:7]!=competence: raise DomainError('Data fora da competência selecionada.')
    with core.db.transaction() as conn:
        for action in ('read','edit','book'):
            require(conn,uid,cid,'fiscal.documents',action)
        row=next((r for r in collect(core,conn,cid) if r['ref']==body['ref']),None)
        if not row or row['period']!=competence:
            raise DomainError('Nota fora da empresa ou competência; reabra a conferência.',404,'not_found')
        old=row.get('event_without_movement') or {}
        if old:
            if (old['request_revision'],old['date'],old['reason'])==(body['revision'],day,reason):
                return old|{'duplicate':True}
            raise DomainError('Registro sem movimento já conferido; consulte seu histórico.',409,'service_event_already_reviewed')
        if row['revision']!=body['revision'] or not row.get('can_register_without_movement'):
            raise DomainError('Confira novamente origem, ambiente, versão e evento da nota.',409,'stale_version')
        ensure_sales_open(conn,cid,competence,'fiscal')
        from .tax_ledger import ensure_unfinalized
        ensure_unfinalized(conn,cid,competence)
        sources=records(conn,cid,SOURCE)
        source=sources[row['source']]
        raw=read_original(conn,cid,source)
        # Revalidate every event byte against its archived source.
        reviewed=[]
        from .service_register import describe
        for event in row['events']:
            archived=sources.get(event['source_id'])
            if not archived or not event.get('eligible_without_movement'):
                continue
            original=read_original(conn,cid,archived)
            observed=describe(conn,cid,original,'evento.xml',archived['period'],
                selected=archived.get('target') or None)
            if observed.get('problem') or observed.get('environment')!='1':
                raise DomainError('Origem do evento não confere; preserve o XML para revisão.',409,'service_event_source')
            if archived['kind']=='event':
                matches=(observed.get('access_key')==row['access_key'] and observed.get('event_kind')==event['event_kind']
                         and observed.get('replacement')==event.get('replacement'))
            else:
                matches=(observed.get('service',{}).get('substituted_key')==row['access_key']
                         and observed.get('access_key')==event.get('replacement'))
            if not matches:
                raise DomainError('Referência do evento diverge da nota.',409,'service_event_source')
            reviewed.append({'source_id':event['source_id'],'sha256':archived['sha256'],
                             'kind':event['event_kind'],'code':event.get('event_code'),
                             'replacement':event.get('replacement'),'date':event.get('event_date')})
        if not reviewed: raise DomainError('Evento sem evidência local compatível.',409,'service_event_source')
        doc=core._document(conn,cid,row['document_id']) if row['document_id'] else None
        if doc:
            from .fiscal_series import find_document
            canonical=find_document(conn,cid,doc)
            if canonical is None or canonical['id']!=doc['id']:
                raise DomainError('Há identidade fiscal divergente; confira os registros antes do evento.',409,'document_conflict')
            if doc['posting_date']!=day:
                raise DomainError('Mantenha a data de escrituração já registrada.',409,'service_posting_date')
            if doc.get('source_hash')!=source['sha256']:
                raise DomainError('A versão registrada não corresponde à origem conferida.',409,'service_source_review')
        else:
            require(conn,uid,cid,'fiscal.imports','import')
            require(conn,uid,cid,'fiscal.documents','create')
            from .nfse_import import read_document
            from .importers import _xml_tree, ImportProblem
            from .core import company_row
            parsed={'documents':[],'issues':[]}
            company=dict(company_row(conn,cid),service_targets=establishments(conn,cid),
                         import_options={'service_establishment':row['target'],'posting_date':day,'reception_environment':'production'})
            try:
                read_document(_xml_tree(raw),'servico-'+source['sha256']+'.xml',company,parsed,digest(raw))
            except (ImportProblem,ValueError) as exc:
                raise DomainError('Original exige revisão antes do registro: '+str(exc),409,'service_source_review') from exc
            candidate=parsed['documents'][0]
            if candidate['key']!=row['access_key'] or candidate['direction']!=row['direction']:
                raise DomainError('Identidade da nota diverge da origem.',409,'service_source_review')
            doc=core._create_document(conn,cid,candidate,actor)
        if (doc['model']!='NFSE' or doc['period']!=competence or doc['status'] not in ('pending','reviewed')
                or doc['journal_id'] or doc.get('environment')!='1'):
            raise DomainError('Documento já possui escrituração ou vínculo; confira a correção própria.',409,'service_event_movement')
        if conn.execute('SELECT 1 FROM titles WHERE company_id=? AND document_id=?',(cid,doc['id'])).fetchone():
            raise DomainError('Há título financeiro vinculado. Revise a cadeia antes de registrar a ausência de movimento.',409,'service_event_movement')
        # Keep original fiscal amounts, taxes, source and payload hash. The book
        # disposition is separate evidence, not an alteration of the XML.
        extra=json.loads(conn.execute('SELECT extra_json FROM documents WHERE company_id=? AND id=?',(cid,doc['id'])).fetchone()[0])
        service=extra['service_bookkeeping']
        service['values']={'accounting':'0.00','base':'0.00','iss':'0.00','iss_withheld':'0.00'}
        service['profile']={'source':'Evento conferido sem movimento fiscal','version':0,'accounting_only':False}
        data={'document_id':doc['id'],'ref':row['ref'],'request_revision':body['revision'],'date':day,
              'reason':reason,'actor':actor,'period':competence,'source_id':row['source'],'sha256':source['sha256'],
              'events':reviewed,'related_source_ids':[e['source_id'] for e in row['events']],
              'no_movement':True,'transmitted':False}
        extra.update(service_event_without_movement=data,document_state='cancelled',
                     cancellation_evidence='service_event_reviewed_no_movement')
        if extra.get('import_posting',{}).get('review_pending'):
            extra['import_posting']['review_pending']=False
        conn.execute("""UPDATE documents SET extra_json=?,status='booked',reviewed_by=?,review_reason=?,
            booked_by=?,book_reason=?,version=version+1 WHERE company_id=? AND id=?""",
            (pack(extra),actor,reason,actor,reason,cid,doc['id']))
        audit(conn,cid,actor,'register-service-event-without-movement','document',doc['id'],data)
        return data
