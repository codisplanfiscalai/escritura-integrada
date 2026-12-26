"""Municipal service books and traceable fiscal/accounting reconciliation."""
import calendar
from .core import company_row, money, period
from .permissions import require
from .service_profiles import RETENTIONS
from .service_register import collect
from .service_workflow import filtered

TITLES={'provided':'Serviços prestados','taken':'Serviços tomados','retentions':'Retenções de serviços',
        'pending':'Pendências dos serviços','reconciliation':'Conferência fiscal × contábil'}


def report(core,cid,uid,kind,params):
    from .core import DomainError
    if kind not in TITLES: raise DomainError('Relatório de serviços inválido.')
    competence=period(params.get('period'))
    year,month=map(int,competence.split('-'))
    with core.db.read(snapshot=True) as conn:
        require(conn,uid,cid,'fiscal.reports','read')
        if kind=='reconciliation': require(conn,uid,cid,'accounting.journals','read')
        company=company_row(conn,cid)
        ledger=collect(core,conn,cid)
        lines=[]
        for source in ledger:
            rows=[(source,1)]
            adj=source.get('correction',{})
            if adj: rows.append((dict(source,period=adj['date'][:7]),-1))
            for r,sign in rows:
                if not filtered([r],competence,params): continue
                if kind in ('provided','taken') and r['direction']!=('outgoing' if kind=='provided' else 'incoming'): continue
                if kind=='pending':
                    if sign<0: continue
                    issue=r['problem'] or ('Conferir e escriturar' if r['booking']!='booked' else
                        'Integração contábil pendente' if r['accounting']=='pending' else '')
                    issue=' · '.join(s for s in (issue,r.get('financial_pending'),r.get('assisted_pending')) if s)
                    if not issue: continue
                elif r['booking']!='booked': continue
                service=r['service']; declared=service.get('declared',{}); fiscal=r.get('fiscal_values',{})
                no_movement=bool(r.get('event_without_movement'))
                gross=fiscal.get('accounting')
                def cents(value): return None if value is None else sign*money(value)
                row={'ref':r['ref'],'document':r['number'],'document_id':r['document_id'],'date':adj['date'] if sign<0 else r.get('issue_date'),
                     'partner_name':r['partner'],'estabelecimento':r['target'],'municipio':service.get('municipality'),
                     'movimento':'Evento sem movimento' if no_movement else 'Correção' if sign<0 else 'Escrituração','situacao':r['situation'],
                     'total_cents':cents(gross),'base_cents':cents(fiscal.get('base')),'iss_cents':cents(fiscal.get('iss'))}
                for key in RETENTIONS:
                    val=service.get('adjustments',{}).get(key,{}).get('value',declared.get(key))
                    row[key+'_cents']=0 if no_movement and val is not None else cents(val)
                if kind=='retentions' and not any(row[k+'_cents'] for k in RETENTIONS): continue
                if kind=='pending': row['pendencia']=issue
                if kind=='reconciliation':
                    jid=adj.get('reversal_id') if sign<0 else r.get('journal_id')
                    if jid:
                        jr=core._journal(conn,cid,jid)
                        # Compare the accrual, accounting for the discounts in the authorized XML.
                        posted=sign*jr['total_cents']
                    else: posted=None
                    discounts=sum(money(declared[k]) for k in ('discount_conditional','discount_unconditional') if declared.get(k) is not None)
                    reference=0 if no_movement else (row['total_cents']-sign*discounts) if gross is not None else None
                    row.update(lancamento=jid,referencia_cents=reference,contabil_cents=posted,
                               diferenca_cents=reference-posted if reference is not None and posted is not None else None)
                lines.append(row)
        fields={k for row in lines for k in row if k.endswith('_cents')}
        totals={k:sum(r[k] for r in lines if r.get(k) is not None) for k in sorted(fields)
                if any(r.get(k) is not None for r in lines)}
        return dict(kind='services-'+kind,title=TITLES[kind],company_name=company['name'],company_id=cid,
                    start=competence+'-01',end=competence+'-'+str(calendar.monthrange(year,month)[1]),
                    scope_note='Livro auxiliar de serviços. Ajustes figuram no período da correção. Registro de evento sem movimento preserva o original, sem efeitos fiscais, contábeis ou financeiros. Valores em branco indicam ausência de valor escriturado ou comparação pendente.',
                    filters={k:v for k,v in params.items() if v and k!='format'},rows=lines,totals=totals)
