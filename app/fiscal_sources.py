"""Prepare existing originals for the standard fiscal import and its confirmation flow."""
import base64
from io import BytesIO
import re
import zipfile

from fastapi import Body, Query, Request
from starlette.concurrency import run_in_threadpool

from .assisted_originals import reference_xml
from .assisted_panel import positions_sql
from .assisted_store import BETA, xml_file
from .core import DomainError, period
from .operational_settings import ensure_import_allowed
from .service_register import establishments
from .sql_support import dialect

SVRS_KEYS = 'nfce-ba-keys-v1'

def _received_origin(name):
    # Fixed internal labels, not caller-provided SQL. Include prior branch
    # suffixes; an event alone does not establish the origin of the invoice.
    return ("EXISTS (SELECT 1 FROM evidence e WHERE e.doc=compared.doc "
            "AND e.kind='xml' AND e.role IN ('emitido','recebido') "
            f"AND (e.origin='{name}' OR e.origin LIKE '{name} · %'))")


ORIGINS = {
    'dfe': 'from_dfe', 'adn': 'from_adn', 'svrs': "length(doc)=44 AND substr(doc,1,2)='29' AND substr(doc,21,2)='65'",
    'nfstock': _received_origin('NF-Stock'),
    'erp': _received_origin('ERP'),
    'agent': _received_origin('Agente'),
    # Compatibility with the prior combined Monitor/ERP selector. Direct
    # legacy ERP XMLs have no intake ticket and must also be discoverable.
    'monitor': '(' + _received_origin('ERP') + ' OR ' + _received_origin('Agente') + ')',
    'all': '1=1',
}


def selection(conn, cid, pa, method, keys=(), search=''):
    if method not in ORIGINS or len(search)>64:
        raise DomainError('Origem ou pesquisa inválida.', 422)
    args = [cid,BETA,period(pa),'all',cid,BETA,cid,'1',cid,BETA]
    sql = positions_sql(conn)
    if method == 'svrs':
        units = list(establishments(conn,cid))
        origin = dialect(conn, "json_extract(result_json,'$.source')", "result_json::jsonb ->> 'source'")
        sql += f""", entered AS (
            SELECT key,{origin} AS source FROM operations WHERE company_id=? AND scope=?
            AND substr(key,3,4)=?
        ), queue_keys AS (
            SELECT doc FROM compared WHERE {ORIGINS['svrs']} UNION SELECT key FROM entered
        ), queue AS (
            SELECT k.doc,coalesce(nullif(c.number,''),substr(k.doc,26,9)) AS number,c.direction,c.xml_hash,
                c.already_booked,c.cancelled,c.service_event,m.source AS entered_via,
                EXISTS (SELECT 1 FROM evidence e WHERE e.doc=k.doc AND e.origin='API RFB' AND e.kind='debito') AS from_receita
            FROM queue_keys k LEFT JOIN compared c ON c.doc=k.doc LEFT JOIN entered m ON m.key=k.doc
        ) SELECT * FROM queue WHERE substr(doc,7,14) IN ("""+','.join('?' for _ in units)+')'
        args += [cid,SVRS_KEYS,pa[2:4]+pa[5:7],*units]
    else:
        sql += ' SELECT doc,number,direction,xml_hash,already_booked,cancelled,service_event FROM compared WHERE ' + ORIGINS[method]
    if keys:
        sql += ' AND doc IN ('+','.join('?' for _ in keys)+')'
        args += list(keys)
    if search:
        sql += ' AND (doc LIKE ? OR number LIKE ?)'
        term='%'+search+'%'; args += [term,term]
    return sql,args


def register(app, core, actor, check_period):
    path='/api/companies/{cid}/fiscal-sources'
    db=core.db

    @app.get(path)
    def sources(cid:int, request:Request, period:str, source:str='all', q:str='', offset:int=Query(0,ge=0)):
        check_period(request,period)
        size=10 if source=='svrs' else 30
        with db.read(snapshot=True) as conn:
            sql,args=selection(conn,cid,period,source,search=q)
            rows=[dict(r) for r in conn.execute(sql+' ORDER BY CASE WHEN xml_hash IS NULL THEN 0 ELSE 1 END, doc LIMIT ? OFFSET ?',(*args,size+1,offset))]
        return {'rows':rows[:size], 'more':len(rows)>size, 'size':size}

    @app.post(path+'/preview')
    def preview(cid:int,request:Request,body:dict=Body(...)):
        pa=body.get('period')
        check_period(request,pa)
        keys=body.get('keys')
        if not isinstance(keys,list) or not 1<=len(keys)<=30 or any(not isinstance(k,str) or not re.fullmatch('[0-9A-Z]{44}|[0-9A-Z]{50}',k) for k in keys):
            raise DomainError('Selecione documentos desta página.',422)
        keys=sorted(set(keys))
        from .reception import ensure_reception_open
        package=BytesIO()
        selected_units=set()
        with db.read(snapshot=True) as conn, zipfile.ZipFile(package,'w') as archive:
            ensure_reception_open(conn,cid,pa+'-01')
            ensure_import_allowed(conn,cid)
            sql,args=selection(conn,cid,pa,body.get('source','all'),keys)
            rows=conn.execute(sql+' ORDER BY doc',args).fetchall()
            if len(rows)!=len(keys) or any(r['already_booked'] or r['cancelled'] or r['service_event'] for r in rows):
                raise DomainError('Atualize a seleção. Há documento escriturado, com evento ou fora do recorte.',409)
            from .importers import _xml_tree
            units=set(establishments(conn,cid))
            for row in rows:
                raw,_=reference_xml(conn,cid,BETA,row['doc'])
                root=_xml_tree(raw)
                if root.tag.endswith('}NFSe'):
                    from .service_register import describe
                    target=describe(conn,cid,raw,'nota.xml',pa).get('target')
                else:
                    info=root.find('.//{*}infNFe') if root.tag.endswith('}nfeProc') else root.find('.//{*}infCte')
                    paths=('emit',) if row['direction']=='emitido' else ('dest','toma4','ide/{*}toma4','rem','receb','exped')
                    candidates={info.findtext('{*}'+p+'/{*}CNPJ') for p in paths} & units
                    target=next(iter(candidates)) if len(candidates)==1 else None
                if target not in units:
                    raise DomainError('Confira o estabelecimento do XML antes da escrituração.',409)
                selected_units.add(target)
                if len(selected_units)>1:
                    raise DomainError('Selecione um estabelecimento por lote para aplicar suas regras fiscais.',409)
                ensure_import_allowed(conn,cid,package.tell()+len(raw))
                archive.writestr(zipfile.ZipInfo(row['doc']+'.xml'),raw)
        return core.preview_import(cid,{'filename':'acervo-fiscal-'+pa+'.zip','period':pa,
            'content_base64':base64.b64encode(package.getvalue()).decode('ascii')},actor(request),service_origin=None,intake_options={'intake_establishment':selected_units.pop()})

    from .nfce_ba import authorized_xml, register_queue
    register_queue(app,db,path,actor,check_period)
    from .nfce_download_api import register as register_batches
    register_batches(app,db,path,check_period)

    @app.post(path+'/svrs/{key}')
    async def attach(cid:int,key:str,period:str,request:Request):
        from .assisted_api import bounded
        check_period(request,period)
        raw=await bounded(request)
        def store():
            with db.transaction() as conn:
                ensure_import_allowed(conn,cid,len(raw))
                sql,args=selection(conn,cid,period,'svrs',[key])
                if not conn.execute(sql,args).fetchone():
                    raise DomainError('Chave de NFC-e BA fora da fila desta empresa e competência.',404)
                if not authorized_xml(raw,key):
                    raise DomainError('Selecione o XML autorizado da NFC-e correspondente à chave.',422)
                try:
                    fid=xml_file(conn,cid,BETA,raw,actor(request),'Portal SVRS',establishment=key[6:20])
                except (ValueError, KeyError, TypeError):
                    raise DomainError('Selecione o XML autorizado da NFC-e desta empresa em produção.',422) from None
                return {'id':fid,'key':key}
        return await run_in_threadpool(store)
