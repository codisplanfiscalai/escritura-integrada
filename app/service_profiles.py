"""Effective-dated service policy. Each publication is immutable, including its account mapping."""
import json

from .core import DomainError, audit, digest, integer, iso_date, now, pack, text
from .permissions import require
from .service_register import establishments, record, records

SCOPE = 'service-profile-v2'
GLOBAL = 'service-profile-global:'
RETENTIONS = ('iss_withheld','inss','irrf','csll','pis','cofins')


def profiles(conn,cid):
    global_rows=[json.loads(r['value']) for r in conn.execute('SELECT value FROM meta WHERE key LIKE ?', (GLOBAL+'%',))]
    return global_rows+list(records(conn,cid,SCOPE).values())


def resolve(conn,cid,doc):
    from .service_bookkeeping import settings
    service=doc.get('service_bookkeeping',{})
    target=service.get('target') or doc.get('issuer' if doc['direction']=='outgoing' else 'recipient',{}).get('tax_id')
    day=service.get('declared_competence') or doc.get('declared_competence') or doc['posting_date']
    candidates=[]
    for p in profiles(conn,cid):
        if p['valid_from']>day or p.get('valid_to') and p['valid_to']<day: continue
        if p['target'] and p['target']!=target: continue
        if p['direction'] and p['direction']!=doc['direction']: continue
        if p['service_code'] and p['service_code']!=service.get('service_code'): continue
        rank=(p['scope']!='global',bool(p['target']),bool(p['service_code']),bool(p['direction']),p['valid_from'],p['version'])
        candidates.append((rank,p))
    old=settings(conn,cid)
    if old['version'] and not any(p['scope']!='global' for _,p in candidates):
        return old
    return max(candidates,key=lambda x:x[0])[1] if candidates else old


def publish(core,cid,uid,actor,data):
    scope=data.get('scope','company')
    if scope not in ('global','company'): raise DomainError('Abrangência inválida.')
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.parameters','edit',admin=scope=='global')
        target=data.get('target','')
        direction=data.get('direction','')
        if target and target not in establishments(conn,cid) or direction not in ('','incoming','outgoing'):
            raise DomainError('Confira o estabelecimento e a operação.')
        start=iso_date(data.get('valid_from'))
        end=iso_date(data['valid_to']) if data.get('valid_to') else ''
        if end and end<start: raise DomainError('Fim anterior à vigência inicial.')
        fields={k:data.get(k) for k in ('base','iss','iss_withheld')}
        if any(type(v) is not bool for v in fields.values()): raise DomainError('Informe os campos do livro de serviços.')
        model=data.get('model_id')
        accounts=data.get('retention_accounts',{})
        if not isinstance(accounts,dict) or set(accounts)-set(RETENTIONS): raise DomainError('Mapeamento de retenção inválido.')
        if scope=='global' and (target or model or accounts): raise DomainError('Contas e estabelecimento pertencem à configuração da empresa.')
        if model or accounts:
            from .account_refs import resolve_account
            require(conn,uid,cid,'accounting.accounts','edit')
            if model: core._master(conn,cid,integer(model,'Modelo'),'accounting_model',True)
            for k,v in accounts.items():
                a=resolve_account(conn,cid,v)
                if not a['active'] or not a['analytical']: raise DomainError('Escolha uma conta analítica ativa para '+k)
                accounts[k]=a['id']
        code=text(data.get('service_code',''),'Código do serviço',False,80)
        identity=dict(scope=scope,target=target,direction=direction,service_code=code)
        versions=[p['version'] for p in profiles(conn,cid) if all(p[k]==v for k,v in identity.items())]
        version=max(versions,default=0)+1
        if data.get('expected_version')!=version-1: raise DomainError('A versão do perfil mudou. Atualize a lista.',409,'stale_version')
        result=dict(identity,**fields,valid_from=start,valid_to=end,version=version,model_id=model,
                    retention_accounts=accounts,source=text(data.get('source'),'Fundamento',True,1000),
                    responsible=actor,created_at=now())
        key=digest([identity,version])
        if scope=='global': conn.execute('INSERT INTO meta(key,value) VALUES(?,?)',(GLOBAL+key,pack(result)))
        else: record(conn,cid,SCOPE,key,result)
        audit(conn,cid,actor,'publish',SCOPE,key,result)
        return result
