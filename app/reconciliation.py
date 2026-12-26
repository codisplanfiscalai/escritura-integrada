"""Conciliação bancária por alocações, com baixa apenas quando solicitada."""
from .sql_support import insert_id
from datetime import date
from .core import DomainError, company_row, audit, decimal_text, integer, money, now, select_one, text, ensure_open
from .permissions import effect, readable

def _linked_cash(title, settlement_id):
    return sum(a['amount_cents'] for a in title['allocations'] if a['settlement_id']==settlement_id)


def _unidentified_links(title):
    return any(a['settlement_id'] is None for a in title['allocations'])


def _nominal_capacity(title):
    """Do not subtract cash (which includes charges/discounts) from principal."""
    unidentified=sum(a['amount_cents'] for a in title['allocations'] if a['settlement_id'] is None)
    linked={a['settlement_id'] for a in title['allocations'] if a['settlement_id'] is not None}
    principal=sum(s['amount_cents'] for s in title['settlements'] if s['id'] in linked)
    return title['amount_cents']-unidentified-principal


class ReconciliationMixin:
    def _bank(self,conn,cid,item_id):
        bank=super()._bank(conn,cid,item_id)
        allocations=[dict(x) for x in conn.execute('''SELECT a.*,t.description AS title_description
            FROM bank_allocations a JOIN titles t ON t.id=a.title_id
            WHERE a.company_id=? AND a.transaction_id=? AND a.reversed_at IS NULL ORDER BY a.id''',(cid,item_id))]
        bank['allocations']=allocations
        bank['allocated_cents']=abs(bank['amount_cents']) if bank['reconciliation'] else sum(x['amount_cents'] for x in allocations)
        bank['remaining_cents']=abs(bank['amount_cents'])-bank['allocated_cents']
        bank['reconciled']=bank['remaining_cents']==0
        return bank

    def bank_suggestions(self,cid,item_id):
        with self.db.read(snapshot=True) as conn:
            bank=self._bank(conn,cid,item_id)
            if bank['reconciled']:return []
            kind='receivable' if bank['amount_cents']>0 else 'payable'
            result=[]
            for r in conn.execute('SELECT id FROM titles WHERE company_id=? AND kind=? AND cancelled=0 ORDER BY due_date',(cid,kind)):
                t=self._title(conn,cid,r['id'])
                if conn.execute('SELECT 1 FROM reconciliations WHERE title_id=?',(t['id'],)).fetchone():continue
                # A recorded settlement is cash evidence, not a new payment.
                has_active_settlement=any(not x['reversed_at'] for x in t['settlements'])
                for settlement in t['settlements']:
                    available_cash=settlement['cash_cents']-_linked_cash(t,settlement['id'])
                    if settlement['reversed_at'] or available_cash<=0:
                        continue
                    delta=abs((date.fromisoformat(settlement['date'])-date.fromisoformat(bank['date'])).days)
                    if delta<=30 and not _unidentified_links(t) and readable(conn,cid,'financial.settlements'):
                        exact=available_cash==bank['remaining_cents']
                        result.append({'link_mode':'settlement','title_id':t['id'],'settlement_id':settlement['id'],
                            'description':t['description'],'amount_cents':available_cash,
                            'principal_cents':settlement['amount_cents'],'cash_cents':settlement['cash_cents'],
                            'balance_cents':t['balance_cents'],'date':settlement['date'],'difference_days':delta,
                            'score':(130 if exact else 60)-min(delta,30),
                            'reason':'Baixa já registrada; confira o valor de caixa. Não gera outra baixa.'})
                if any(a['settlement_id'] is not None for a in t['allocations']) or has_active_settlement and not _unidentified_links(t):
                    continue
                available=_nominal_capacity(t)
                delta=abs((date.fromisoformat(t['due_date'])-date.fromisoformat(bank['date'])).days)
                if available>0 and delta<=30:
                    exact=available==bank['remaining_cents']
                    individual=exact and not bank['allocations'] and not t['allocations']
                    result.append({'link_mode':'individual' if individual else 'allocation','title_id':t['id'],'description':t['description'],'amount_cents':available,
                        'balance_cents':t['balance_cents'],'date':t['due_date'],'difference_days':delta,
                        'score':(100 if exact else 30)+(20 if t['document'] and t['document']==bank['reference'] else 0)-min(delta,30),
                        'reason':('Mesmo valor disponível' if exact else 'Possível parcela ou agrupamento')+'; confirme documento e participante.'})
            return sorted(result,key=lambda x:(-x['score'],x['title_id'],x.get('settlement_id',0)))[:30]

    def allocate_bank(self,cid,item_id,payload,actor):
        reason=text(payload.get('reason'),'Conferência da conciliação',True,1000)
        entries=payload.get('allocations',[])
        if not isinstance(entries,list) or not 1<=len(entries)<=100:
            raise DomainError('Informe de 1 a 100 alocações.')
        with self.db.transaction() as conn:
            if any(isinstance(e,dict) and e.get('settlement_id') is not None for e in entries):
                effect(conn,cid,'financial.settlements','read')
            scope='bank-allocate:'+str(item_id)
            key,hashed,previous=self._operation(conn,cid,scope,payload)
            if previous:return previous
            bank=self._bank(conn,cid,item_id)
            ensure_open(conn,cid,bank['date'][:7],'financial')
            if bank['reconciled']:raise DomainError('Movimento já conciliado.',409)
            if any(not isinstance(e,dict) for e in entries):raise DomainError('Alocação inválida.')
            identities=[]
            for e in entries:
                tid=integer(e.get('title_id'),'Título')
                sid=integer(e['settlement_id'],'Baixa') if e.get('settlement_id') is not None else None
                identities.append((tid,sid))
            if len(set(identities))!=len(identities):raise DomainError('Título ou baixa repetida no rateio.')
            if any(sid is None and sum(other==tid for other,_ in identities)>1 for tid,sid in identities):
                raise DomainError('Separe vínculos por título de vínculos por baixa existente.')
            if payload.get('settle') is True and any(sid is not None for _,sid in identities):
                raise DomainError('Uma baixa existente não pode ser registrada novamente.')
            total=sum(money(e.get('amount'),'Valor da alocação',positive=True) for e in entries)
            if total>bank['remaining_cents']:raise DomainError('Rateio excede o saldo bancário disponível.')
            ids=[]
            for index,e in enumerate(entries):
                tid=integer(e.get('title_id'),'Título');t=self._title(conn,cid,tid)
                amount=money(e.get('amount'),positive=True)
                if t['cancelled'] or t['kind']!=('receivable' if bank['amount_cents']>0 else 'payable'):
                    raise DomainError('Título incompatível com o sentido do movimento.')
                if conn.execute('SELECT 1 FROM reconciliations WHERE title_id=?',(tid,)).fetchone():
                    raise DomainError('Título já possui conciliação individual.',409)
                settlement=None
                if e.get('settlement_id') is not None:
                    settlement=select_one(conn,'settlements',cid,integer(e['settlement_id'],'Baixa'))
                    if settlement['title_id']!=tid or settlement['reversed_at']:
                        raise DomainError('Baixa estornada ou pertencente a outro título.',409,'settlement_mismatch')
                    if _unidentified_links(t):
                        raise DomainError('Há vínculo sem baixa identificada neste título. Desfaça-o antes de vincular a baixa específica.',409,'ambiguous_allocation')
                    if amount>settlement['cash_cents']-_linked_cash(t,settlement['id']):
                        raise DomainError('Rateio excede o caixa da baixa ainda não conciliado.',409,'settlement_cash_exceeded')
                else:
                    if payload.get('settle') is not True and (any(a['settlement_id'] is not None for a in t['allocations']) or (any(not s['reversed_at'] for s in t['settlements']) and not _unidentified_links(t))):
                        raise DomainError('Selecione a baixa específica ou registre uma nova baixa para não misturar caixa e principal.',409,'ambiguous_allocation')
                    available=_nominal_capacity(t)
                    if amount>available:raise DomainError('Rateio excede o principal do título ainda não conciliado.',409)
                if payload.get('settle') is True:
                    settlement=self._settle(conn,cid,tid,{'amount':decimal_text(amount),'date':bank['date'],
                        'reason':reason,'version':e.get('version'),'idempotency_key':f'bank:{item_id}:{key}:{index}',
                        'lines':e.get('lines',[])},actor)['settlement']
                aid=insert_id(conn,'INSERT INTO bank_allocations(company_id,transaction_id,title_id,amount_cents,settlement_id,reason,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)',(cid,item_id,tid,amount,settlement['id'] if settlement else None,reason,now(),actor))
                ids.append(aid)
            result={'bank':self._bank(conn,cid,item_id),'allocation_ids':ids,'settlements_created':len(ids) if payload.get('settle') is True else 0}
            audit(conn,cid,actor,'allocate','bank_transaction',item_id,{'reason':reason,'ids':ids,'settle':payload.get('settle') is True})
            self._record_operation(conn,cid,scope,key,hashed,result)
            return result

    def reverse_allocation(self,cid,item_id,payload,actor):
        reason=text(payload.get('reason'),'Motivo para desfazer o vínculo',True,1000)
        with self.db.transaction() as conn:
            a=select_one(conn,'bank_allocations',cid,item_id)
            bank=self._bank(conn,cid,a['transaction_id'])
            ensure_open(conn,cid,bank['date'][:7],'financial')
            if a['reversed_at']:raise DomainError('Vínculo já desfeito.',409)
            conn.execute('UPDATE bank_allocations SET reversed_at=? WHERE id=?',(now(),item_id))
            audit(conn,cid,actor,'unallocate','bank_transaction',a['transaction_id'],{'allocation_id':item_id,'reason':reason,'settlement_preserved':a['settlement_id']})
            return {'bank':self._bank(conn,cid,a['transaction_id']),'settlement_preserved':a['settlement_id']}

    def partner_reconciliation(self,cid):
        with self.db.read(snapshot=True) as conn:
            return self._partner_reconciliation(conn,cid)

    def _partner_reconciliation(self,conn,cid,start=None,end=None):
        # Origin/settlement comparison is independent of bank reconciliation.
        company_row(conn,cid)
        sql='SELECT id FROM titles WHERE company_id=?'
        args=[cid]
        if start is not None and end is not None:
            sql+=' AND due_date BETWEEN ? AND ?';args.extend((start,end))
        result=[]
        for row in conn.execute(sql+' ORDER BY due_date,id',args):
            t=self._title(conn,cid,row['id'])
            settled=sum(s['amount_cents'] for s in t['settlements'] if not s['reversed_at'])
            result.append({'title_id':t['id'],'partner_name':t['partner_name'],'kind':t['kind'],
                'document':t['document'],'document_id':t['document_id'],'due_date':t['due_date'],
                'amount_cents':t['amount_cents'],'paid_cents':settled,'balance_cents':t['balance_cents'],
                'status':t['status'],'consistent':settled==t['paid_cents'],
                'settlement_ids':[s['id'] for s in t['settlements']],'bank_ids':[a['transaction_id'] for a in t['allocations']]})
        return result
