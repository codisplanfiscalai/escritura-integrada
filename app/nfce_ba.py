"""Company-scoped work queue for Bahia NFC-e and locally archived authorized XMLs."""
from io import BytesIO
import re
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Body, Query, Request
from fastapi.responses import Response

from .assisted_originals import reference_xml
from .assisted_store import BETA
from .core import DomainError, audit, digest, now, pack
from .fiscal_sources import SVRS_KEYS, selection
from .importers import _xml_tree
from .intake import queue_original
from .permissions import require
from .service_register import establishments


def key_problem(key, units, year):
    if not re.fullmatch(r'29[0-9]{4}[0-9A-Z]{12}[0-9]{2}65[0-9]{22}',key):
        return 'Informe uma chave de NFC-e da Bahia (44 posições, UF 29 e modelo 65).'
    remainder = sum((ord(c)-48)*(i%8+2) for i,c in enumerate(reversed(key[:-1])))%11
    if int(key[-1]) != (11-remainder if remainder>1 else 0):
        return 'Dígito verificador inválido.'
    if key[6:20] not in units:
        return 'Emitente fora dos estabelecimentos da empresa ativa.'
    if key[2:4] != year[-2:] or not '01'<=key[4:6]<='12':
        return 'Confira o exercício ativo e o mês na chave.'
    return ''


def add_keys(conn,cid,raw,source,year,actor):
    if not isinstance(raw,str) or source not in ('manual','txt') or not raw.strip():
        raise DomainError('Digite as chaves ou escolha um arquivo TXT.',422)
    if len(raw)>1024*1024:
        raise DomainError('Divida o texto em arquivos de até 1 MiB.',413)
    units=set(establishments(conn,cid))
    inserted=duplicates=invalid_count=0
    invalid=[]
    months=set()
    data={'source':source}
    for line,entry in enumerate(raw.lstrip('\ufeff').splitlines(),1):
        for part in re.split(r'[,;]',entry):
            key=''.join(part.upper().split())
            if not key:
                continue
            problem=key_problem(key,units,year)
            if problem:
                invalid_count+=1
                if len(invalid)<50:
                    invalid.append({'line':line,'reason':problem})
                continue
            added=conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING""",(cid,SVRS_KEYS,key,digest(data),pack(data),now()))
            inserted+=added.rowcount
            duplicates+=1-added.rowcount
            months.add(year+'-'+key[4:6])
    if not inserted and not duplicates and not invalid_count:
        raise DomainError('Nenhuma chave encontrada.',422)
    audit(conn,cid,actor,'add','nfce-ba',source,{'inserted':inserted,'duplicates':duplicates,'invalid':invalid_count})
    return {'added':inserted,'duplicates':duplicates,'invalid_count':invalid_count,'errors':invalid,'months':sorted(months)}


def authorized_xml(raw,key):
    try:
        root=_xml_tree(raw)
    except ValueError:
        return False
    return authorized_tree(root,key)


def authorized_tree(root,key):
    ns='{http://www.portalfiscal.inf.br/nfe}'
    info=root.find(ns+'NFe/'+ns+'infNFe')
    prot=root.find(ns+'protNFe/'+ns+'infProt')
    return (root.tag==ns+'nfeProc' and info is not None and prot is not None
            and info.get('Id')=='NFe'+key and info.findtext(ns+'ide/'+ns+'mod')=='65'
            and info.findtext(ns+'emit/'+ns+'CNPJ')==key[6:20]
            and info.findtext(ns+'ide/'+ns+'tpAmb')==prot.findtext(ns+'tpAmb')=='1'
            and prot.findtext(ns+'chNFe')==key and prot.findtext(ns+'cStat') in ('100','150')
            and bool(prot.findtext(ns+'nProt')))


def originals(conn,cid,pa,keys):
    if not keys or len(keys)>10 or len(set(keys))!=len(keys) or any(not re.fullmatch('[A-Z0-9]{44}',k) for k in keys):
        raise DomainError('Selecione de uma a dez chaves diferentes.',422)
    sql,args=selection(conn,cid,pa,'svrs',keys)
    visible={r['doc'] for r in conn.execute(sql,args)}
    if visible!=set(keys):
        raise DomainError('Chave fora da fila desta empresa e competência.',404)
    for key in keys:
        raw,_=reference_xml(conn,cid,BETA,key)
        if not authorized_xml(raw,key):
            raise DomainError('O original disponível não contém a NFC-e autorizada desta chave.',422)
        yield key,raw


def register_queue(app,db,path,actor,check_period):
    @app.post(path+'/svrs-keys')
    def add(cid:int,request:Request,body:dict=Body(...)):
        pa=check_period(request,body.get('period'))
        with db.transaction() as conn:
            return add_keys(conn,cid,body.get('text'),body.get('source'),pa[:4],actor(request))

    @app.get(path+'/svrs/receita')
    def last_request(cid:int,request:Request):
        with db.read() as conn:
            require(conn,request.state.session['user']['id'],cid,'fiscal.assessments','read')
            row=conn.execute("""SELECT id,state,created,detail FROM rtc_requests WHERE company_id=?
                AND env=? AND kind='debito' ORDER BY id DESC LIMIT 1""",(cid,BETA)).fetchone()
            return {'last':dict(row) if row else None}

    @app.post(path+'/svrs/{key}/nfstock')
    def collect_key(cid:int,key:str,period:str,request:Request):
        from .nfstock import NO_XML, original
        from .operational_settings import ensure_import_allowed
        pa=check_period(request,period)
        uid=request.state.session['user']['id']
        service=app.state.nfstock
        target=key[6:20]
        with db.read(snapshot=True) as conn:
            config=service.access(conn,cid,uid,target,True,require_enabled=True)
            sql,args=selection(conn,cid,pa,'svrs',[key])
            row=conn.execute(sql,args).fetchone()
            if not row:
                raise DomainError('Chave fora da fila desta empresa e competência.',404)
            if row['xml_hash']:
                return {'state':'available'}
        response=service.remote(config,target,lookup=lambda crm,t,token:service.ranges.fetch_key(crm,t,token,key))
        if not isinstance(response,dict) or response.get('chave')!=key:
            raise DomainError('O NF-Stock devolveu outra referência.',502)
        nsu,raw=original(service.hydrate(config,target,response),1)
        if raw is NO_XML or not authorized_xml(raw,key):
            raise DomainError('O NF-Stock não devolveu o XML autorizado desta NFC-e.',422)
        with db.transaction() as conn:
            current=service.access(conn,cid,uid,target,True,require_enabled=True)
            if current['revision']!=config['revision']:
                raise DomainError('Os parâmetros mudaram. Repita a consulta da chave.',409)
            ensure_import_allowed(conn,cid,len(raw))
            queued=queue_original(conn,cid,'nfstock:'+config['connection'],target,'documental',
                                  'NF-Stock',f'nfstock-{nsu}.xml',raw)
            return {'state':'queued','protocol':queued['protocol']}

    @app.get(path+'/svrs/{key}/original')
    def original(cid:int,key:str,period:str,request:Request):
        pa=check_period(request,period)
        with db.read(snapshot=True) as conn:
            _,raw=next(originals(conn,cid,pa,[key]))
        return Response(raw,media_type='application/xml',headers={
            'Content-Disposition':f'attachment; filename="{key}.xml"','Cache-Control':'no-store'})

    @app.get(path+'/svrs/originais')
    def bundle(cid:int,period:str,request:Request,keys:str=Query(max_length=449)):
        pa=check_period(request,period)
        out=BytesIO()
        with db.read(snapshot=True) as conn, ZipFile(out,'w',ZIP_DEFLATED) as archive:
            for key,raw in originals(conn,cid,pa,keys.split(',')):
                archive.writestr(key+'.xml',raw)
        return Response(out.getvalue(),media_type='application/zip',headers={
            'Content-Disposition':f'attachment; filename="nfce-ba-{pa}.zip"','Cache-Control':'no-store'})
