"""Accruals and event corrections using the existing models, chart and journal writer."""
from .core import DomainError, audit, decimal_text, digest, iso_date, money, text
from .permissions import require
from .fiscal_sales_accounting import ensure_sales_open, journal_lines
from .service_profiles import RETENTIONS, resolve
from .service_register import CORRECTION, collect, record, records, payment_status, payments
from .service_workflow import assert_bookable


def plan(core,conn,cid,doc):
    from .account_refs import resolve_account
    if doc['model']!='NFSE' or doc['status']!='booked':
        raise DomainError('Escriture a NFS-e antes da integração.')
    if doc.get('service_event_without_movement'): raise DomainError('Evento registrado sem movimento; não há lançamento a gerar.')
    if doc['journal_id']: raise DomainError('Já existe um lançamento vinculado.')
    assert_bookable(conn,cid,doc)
    ensure_sales_open(conn,cid,doc['period'],'accounting')
    policy=resolve(conn,cid,doc)
    if not policy.get('model_id'):
        raise DomainError('Selecione no perfil um modelo contábil validado para a operação e vigência.')
    model=core._model_lines(conn,cid,policy['model_id'],doc)
    service=doc['service_bookkeeping']
    amounts=service.get('declared',{})
    if amounts.get('net') is None or amounts.get('gross') is None:
        raise DomainError('Valor bruto ou líquido ausente no XML. Confira a composição.')
    if service.get('iss_mode') not in ('1','2','3'):
        raise DomainError('Responsabilidade pela retenção do ISS ausente. Confira a origem.')
    if service.get('iss_mode')=='3' and doc['direction']=='incoming':
        raise DomainError('ISS retido pelo intermediário. Revise a obrigação e a contraparte antes da integração.')
    mode=service.get('federal_mode')
    required=set()
    if mode in ('1','3','4','5','9'): required.add('pis')
    if mode in ('1','3','4','6','7'): required.add('cofins')
    if mode in ('3','7','8','9'): required.add('csll')
    if any(amounts.get(field) is None for field in required):
        raise DomainError('O XML indica retenção federal sem discriminar todos os valores. Confira PIS, Cofins e CSLL.')
    withheld={}
    for field in RETENTIONS:
        v=service.get('adjustments',{}).get(field,{}).get('value',amounts.get(field))
        if v is not None: withheld[field]=money(v)
    if service.get('iss_mode') in ('2','3') and 'iss_withheld' not in withheld:
        raise DomainError('Valor de ISS retido ausente.')
    declared_total=amounts.get('total_withheld')
    if declared_total is not None and money(declared_total)!=sum(withheld.values()):
        raise DomainError('Total das retenções diverge dos valores discriminados.')
    booked=money(service.get('values',{}).get('accounting') or amounts['gross'])
    discounts=sum(money(amounts[k]) for k in ('discount_unconditional','discount_conditional') if amounts.get(k) is not None)
    accrued=booked-discounts
    net=money(amounts['net'])
    if not accrued or accrued!=net+sum(withheld.values()):
        raise DomainError('Bruto, descontos, retenções e líquido não conciliam. Revise a composição.')
    outgoing=doc['direction']=='outgoing'
    side='debit' if outgoing else 'credit'
    other='credit' if outgoing else 'debit'
    counter=model[0 if outgoing else 1]
    nominal=model[1 if outgoing else 0]
    lines=[]
    def add(account,side_,amount,participant=None):
        if not amount: return
        lines.append(dict(account_id=account,debit=decimal_text(amount if side_=='debit' else 0),
                          credit=decimal_text(amount if side_=='credit' else 0),
                          participant_id=participant,cost_center_id=counter.get('cost_center_id')))
    add(nominal['account_id'],other,accrued)
    add(counter['account_id'],side,net,doc.get('participant_id'))
    for field,amount in withheld.items():
        if not amount: continue
        account=policy['retention_accounts'].get(field)
        if not account: raise DomainError('Falta conta contábil da retenção '+field+'.')
        account=resolve_account(conn,cid,account)
        if not account['analytical'] or not account['active'] or account['id'] in (nominal['account_id'],counter['account_id']):
            raise DomainError('Confira a conta analítica da retenção '+field+'.')
        add(account['id'],side,amount)
    normalized,total=core._normalize_lines(conn,cid,lines)
    return dict(document_id=doc['id'],version=doc['version'],lines=lines,debit_cents=total,credit_cents=total,
                model_id=policy['model_id'],profile_version=policy['version'],
                financial_pending=payment_status(amounts.get('net'),payments(conn,cid).get(doc['id'])),
                fingerprint=digest([doc['id'],doc['version'],policy,normalized]))


def integrate(core,cid,uid,actor,body,confirm=False):
    ids=body.get('documents')
    if not isinstance(ids,list) or not ids or any(type(i)!=int for i in ids): raise DomainError('Selecione as NFS-e.')
    intent=body.get('fingerprints',{})
    result=[]
    for did in dict.fromkeys(ids):
        try:
            ctx=core.db.transaction() if confirm else core.db.read(snapshot=True)
            with ctx as conn:
                require(conn,uid,cid,'fiscal.documents','read')
                require(conn,uid,cid,'accounting.accounts','read')
                require(conn,uid,cid,'accounting.journals','create' if confirm else 'read')
                doc=core._document(conn,cid,did)
                if doc['period']!=body.get('period') or doc['model']!='NFSE': raise DomainError('Seleção fora da competência ou do livro.')
                if doc['journal_id']:
                    result.append(dict(document_id=did,journal_id=doc['journal_id'],result='ignored'))
                    continue
                preview=plan(core,conn,cid,doc)
                if confirm:
                    if intent.get(str(did))!=preview['fingerprint']: raise DomainError('Prévia alterada. Confira as partidas novamente.',409,'stale_version')
                    journal=core._create_journal(conn,cid,dict(date=doc['posting_date'],document=doc['number'],
                        history='NFS-e '+doc['number']+' · '+doc['partner_name'],lines=preview['lines'],
                        idempotency_key='service-journal:'+str(did)),actor)
                    conn.execute('UPDATE documents SET journal_id=?,version=version+1 WHERE company_id=? AND id=?',
                                 (journal['id'],cid,did))
                    audit(conn,cid,actor,'integrate-service','document',did,dict(preview,journal_id=journal['id']))
                    preview.update(result='integrated',journal_id=journal['id'])
                else: preview['result']='ready'
                result.append(preview)
        except DomainError as error:
            if error.status==403: raise
            result.append(dict(document_id=did,result='review',reason=error.detail))
    return {'results':result}


def correct(core,cid,uid,actor,body):
    day=iso_date(body.get('date'))
    reason=text(body.get('reason'),'Justificativa da correção',True,1000)
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.documents','book')
        require(conn,uid,cid,'fiscal.documents','edit')
        doc=core._document(conn,cid,body.get('document_id'))
        if doc.get('service_event_without_movement'): raise DomainError('Evento registrado sem movimento; não há escrituração econômica a corrigir.',409,'service_event_no_movement')
        if doc['model']!='NFSE' or doc['status']!='booked': raise DomainError('Selecione a NFS-e escriturada.')
        previous=records(conn,cid,CORRECTION).get(str(doc['id']))
        if previous: return dict(previous,duplicate=True)
        row=next(r for r in collect(core,conn,cid) if r['document_id']==doc['id'])
        if row['revision']!=body.get('revision') or row['situation'] not in ('cancelled','substituted'):
            raise DomainError('Confira o evento registrado e a versão do documento.',409,'stale_version')
        if day<doc['posting_date']: raise DomainError('Correção anterior à escrituração.')
        ensure_sales_open(conn,cid,day[:7],'fiscal')
        from .tax_ledger import ensure_unfinalized
        ensure_unfinalized(conn,cid,day[:7])
        reversal_id=None
        if doc['journal_id']:
            require(conn,uid,cid,'accounting.journals','reverse')
            ensure_sales_open(conn,cid,day[:7],'accounting')
            original=core._journal(conn,cid,doc['journal_id'])
            count=conn.execute('SELECT COUNT(*) FROM documents WHERE company_id=? AND journal_id=?',(cid,original['id'])).fetchone()[0]
            if count!=1 or original['reversed_by']: raise DomainError('Revise o lançamento compartilhado ou já estornado.')
            reversal=core._create_journal(conn,cid,dict(date=day,document=doc['number'],history='Estorno de NFS-e · '+reason,
                 lines=journal_lines(original['lines'],reverse=True),idempotency_key='service-reversal:'+str(doc['id'])),actor,
                 reversal_of=original['id'])
            reversal_id=reversal['id']
        correction=dict(document_id=doc['id'],original_period=doc['period'],date=day,reason=reason,
                        actor=actor,reversal_id=reversal_id,events=row['events'],values=row['fiscal_values'])
        record(conn,cid,CORRECTION,str(doc['id']),correction)
        audit(conn,cid,actor,'correct-service','document',doc['id'],correction)
        return correction
