"""Conferência do acervo nacional no servidor. Executar com python -m app.service_reprocess."""
import argparse
import json
import os
from pathlib import Path
from .core import DomainError, digest, period
from .importers import _xml_tree
from .nfse_import import NS
from .service_register import SOURCE, capture_source, describe, establishments, records
from .file_store import read_file
from .permissions import require
from .fiscal_sales_accounting import ensure_sales_open


def candidates(conn,cid):
    from .auditor_sources import original_xmls
    from .reception_service import RUN_SCOPE
    for row in conn.execute('SELECT key,result_json FROM operations WHERE company_id=? AND scope=? ORDER BY created_at,key',(cid,RUN_SCOPE)):
        receipt=json.loads(row['result_json'])
        if receipt.get('provider')!='nfse_adn': continue
        for entry in receipt.get('entries',[]):
            if entry.get('document_type') not in ('NFSE','EVENTO'): continue
            yield dict(channel='adn',reference=row['key']+':'+entry['nsu'],name='adn-'+entry['nsu']+'.xml',
                       filing=receipt['period'],file_id=entry.get('file_id'),sha=entry.get('sha256'),
                       context=dict(selected=receipt.get('target_tax_id'),transport_key=entry.get('access_key'),
                                    transport_environment=receipt.get('environment')))
    for row in conn.execute('SELECT id,filename,period,parsed_json,options_json FROM imports WHERE company_id=? ORDER BY id',(cid,)):
        opts=json.loads(row['options_json'])
        if opts.get('reception_provider') or row['filename'].startswith('servico-') and opts.get('service_establishment'): continue
        parsed=json.loads(row['parsed_json'])
        sources={s['sha256']:s['file'] for s in parsed.get('sources',[]) if s['file'].lower().endswith('.xml')}
        if not sources: continue
        raw=conn.execute('SELECT original FROM imports WHERE company_id=? AND id=?',(cid,row['id'])).fetchone()[0]
        if not raw:
            yield dict(channel='xml',reference=str(row['id']),filing=row['period'],error='Original removido; recuperar a partir de cópia conferida.')
            continue
        try:
            for name,content in original_xmls(row['filename'],bytes(raw)):
                root=_xml_tree(content)
                if root.tag not in ('{'+NS+'}NFSe','{'+NS+'}evento'): continue
                sha=digest(content);name=sources.get(sha,name)
                yield dict(channel=parsed.get('service_origin') or 'xml',reference=str(row['id'])+':'+name,name=name,
                           filing=row['period'],raw=content,sha=sha,context=dict(selected=opts.get('service_establishment')))
        except (ValueError,DomainError) as error:
            yield dict(channel='xml',reference=str(row['id']),filing=row['period'],error='Arquivo pendente de conferência: '+str(error))


def reprocess(core,cid,target,competence,uid,apply=False):
    competence=period(competence)
    ctx=core.db.transaction() if apply else core.db.read(snapshot=True)
    results=[]
    with ctx as conn:
        require(conn,uid,cid,'fiscal.imports','import' if apply else 'read')
        require(conn,uid,cid,'fiscal.documents','read')
        if target and target not in establishments(conn,cid): raise DomainError('Estabelecimento fora da empresa.')
        if apply: ensure_sales_open(conn,cid,competence,'fiscal')
        actor=conn.execute('SELECT username FROM users WHERE id=?',(uid,)).fetchone()['username']
        existing=records(conn,cid,SOURCE)
        for c in candidates(conn,cid):
            if c.get('context',{}).get('selected') and target and target!=c['context']['selected']: continue
            display={'channel':c['channel'],'reference':c['reference']}
            try:
                if 'error' in c:
                    if c['filing']==competence: results.append(dict(display,action='review',reason=c['error']))
                    continue
                raw=c.get('raw') or bytes(read_file(conn,cid,c['file_id'])['content'])
                if digest(raw)!=c['sha']: raise DomainError('Hash divergente; origem preservada.')
                info=describe(conn,cid,raw,c['name'],c['filing'],**c['context'])
                if (info.get('declared_competence') or c['filing'])[:7]!=competence: continue
                if target and info['target']!=target: continue
                display.update(key=info['access_key'],role=info['direction'])
                source_id=digest([c['channel'],c['reference'],c['sha']])
                if source_id in existing: action='ignored'
                else:
                    match=any(s['environment']==info['environment'] and s['access_key']==info['access_key']
                              and s['target']==info['target'] for s in existing.values())
                    action='review' if info['problem'] or info['kind']=='event' and not match else 'linked' if match else 'created'
                    if apply:
                        capture_source(core.db,conn,cid,raw,c['name'],c['filing'],actor,c['channel'],c['reference'],
                                       file_id=c.get('file_id'),**c['context'])
                    existing[source_id]=info
                results.append(dict(display,action=action,reason=info['problem']))
            except (DomainError,ValueError) as error:
                results.append(dict(display,action='review',reason=str(error)))
    return dict(mode='apply' if apply else 'simulation',company=cid,establishment=target,period=competence,
                totals={k:sum(r['action']==k for r in results) for k in ('created','linked','ignored','review')},results=results)


def main():
    parser=argparse.ArgumentParser(description='Conferir e reindexar os XMLs já recebidos. Simulação por padrão.')
    parser.add_argument('--empresa',type=int,required=True)
    parser.add_argument('--estabelecimento',default='')
    parser.add_argument('--competencia',required=True)
    parser.add_argument('--usuario',type=int,required=True,help='ID do operador responsável com acesso à empresa')
    parser.add_argument('--aplicar',action='store_true',help='Gravar somente vínculos e pendências de origem.')
    args=parser.parse_args()
    if os.getenv('ESCRITURA_DATABASE_BACKEND')!='postgresql': parser.error('Selecione a base PostgreSQL do servidor de teste.')
    from .postgres_operational import OperationalDatabase,settings_from_env
    from .business import BusinessCore
    db=OperationalDatabase(settings_from_env(),Path(os.getenv('ESCRITURA_DATA_DIR','/data')),upgrade=False)
    result=reprocess(BusinessCore(db),args.empresa,args.estabelecimento,args.competencia,args.usuario,args.aplicar)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
