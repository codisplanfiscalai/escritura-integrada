"""Incremental Alterdata MS-Exportação ingestion into the existing fiscal inbox."""
import asyncio
from base64 import b64decode, b64encode
import json
import logging
import re
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request as RemoteRequest, build_opener

from Cryptodome.Cipher import AES
from fastapi import Body, Request

from .core import DomainError, audit, digest, now, pack
from .importers import _xml_tree
from .intake import queue_original, requeue
from .permissions import require
from .reception_configuration import target_company
from .reception_vault import CompanyA1Vault
from .service_register import establishments

HOST = 'https://ms-exportacao-nfstock.pack.alterdata.com.br'
CONFIG, CURSOR, HISTORY = 'nfstock-config-v1', 'nfstock-cursor-v1', 'nfstock-history-v1'
PAGE_SIZE, MAX_PAGES = 25, 40
LIMIT, LEASE = 24 * 1024 * 1024, 15 * 60
MODELS = {'55', '65', '57', 'NFE', 'NFCE', 'CTE'}
ROOTS = {'{http://www.portalfiscal.inf.br/nfe}nfeProc',
         '{http://www.portalfiscal.inf.br/nfe}procEventoNFe',
         '{http://www.portalfiscal.inf.br/cte}cteProc',
         '{http://www.portalfiscal.inf.br/cte}procEventoCTe'}
NO_XML = object()
LOGGER = logging.getLogger(__name__)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_page(crm, target, token, cursor, page, *, xml=True):
    filters = urlencode({'Tamanho': PAGE_SIZE if xml else 1, 'Pagina': page, 'Xml': str(xml).lower()})
    url = f'{HOST}/api/v1/{crm}/{target}/documentos/{cursor}/novos?{filters}'
    request = RemoteRequest(url, headers={'Accept': 'application/json', 'Authorization': f'Bearer {token}'})
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            raw = response.read(LIMIT + 1)
    except HTTPError as exc:
        if exc.code == 429:
            from email.utils import parsedate_to_datetime
            wait = exc.headers.get('Retry-After', '')
            try:
                seconds = int(wait) if wait.isdigit() else int(parsedate_to_datetime(wait).timestamp()-time.time())
            except (ValueError, TypeError, OverflowError):
                seconds = 60
            error = DomainError('Limite de consultas do NF-Stock. Aguarde antes de retomar.',429,'nfstock_rate_limit')
            error.wait = max(1, min(seconds, 86400))
            raise error from None
        if exc.code in (401,403):
            raise DomainError('NF-Stock recusou o token ou o acesso ao estabelecimento.',422,'nfstock_access') from None
        raise DomainError('MS-Exportação respondeu com erro.',502,'nfstock_remote') from None
    except (OSError, TimeoutError):
        raise DomainError('MS-Exportação indisponível ou tempo de consulta excedido.',504,'nfstock_timeout') from None
    try:
        if len(raw) > LIMIT:
            raise ValueError
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise DomainError('Resposta do NF-Stock fora dos limites ou do contrato JSON.',502,'nfstock_contract') from None


def parse_page(data, page):
    if not isinstance(data, dict):
        raise DomainError('Formato inesperado do NF-Stock.',502,'nfstock_contract')
    total, pages, number = (data.get(key) for key in ('total','paginas','pagina'))
    items = data.get('documentos')
    if (any(type(n) is not int or n < 0 for n in (total,pages,number))
            or not isinstance(items,list) or len(items)>PAGE_SIZE
            or (items and (number!=page or pages<page or total<len(items)))
            or (not items and (total!=0 or pages>1 or number not in (0,page)))):
        raise DomainError('Paginação inesperada do NF-Stock.',502,'nfstock_contract')
    return total, pages, items


def original(item, cursor):
    nsu = item.get('nsu') if isinstance(item,dict) else None
    if type(nsu) is not int or not cursor <= nsu < 2**63 or nsu<1:
        raise DomainError('NSU inválido retornado pelo NF-Stock.',502,'nfstock_contract')
    raw = item.get('xml')
    model = str(item.get('modelo','')).replace('-','').upper()
    if not isinstance(raw,str) or not raw.strip():
        if model and model not in MODELS:
            return nsu, NO_XML
        raise DomainError('Documento sem XML no lote; a coleta pode ser retomada.',502,'nfstock_missing_xml')
    try:
        raw = raw.encode()
        if not raw.lstrip().startswith((b'<',b'\xef\xbb\xbf')):
            raw = b64decode(raw,validate=True)
        root = _xml_tree(raw)
    except (ValueError, UnicodeError):
        raise DomainError('XML inválido no lote do NF-Stock; a coleta pode ser retomada.',502,'nfstock_invalid_xml') from None
    if root.tag not in ROOTS:
        if model in MODELS:
            raise DomainError('Leiaute NF-e, NFC-e ou CT-e incompatível no lote.',502,'nfstock_invalid_xml')
        return nsu, NO_XML
    return nsu, raw


def record(conn,cid,scope,key):
    row = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                       (cid,scope,key)).fetchone()
    return json.loads(row[0]) if row else {}


def remember(conn,cid,scope,key,data):
    conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key)
        DO UPDATE SET request_hash=excluded.request_hash,result_json=excluded.result_json""",
        (cid,scope,key,digest(data),pack(data),now()))


class NFStock:
    def __init__(self, db, fetch=fetch_page, clock=time.time, vault=None):
        self.db, self.fetch, self.clock = db, fetch, clock
        self.vault = vault or CompanyA1Vault(db)

    def token(self,cid,config,raw=None):
        identity = config['connection']
        aad = f'nfstock:{cid}:{identity}:{config["crm"]}'.encode()
        key = self.vault.key(identity,create=raw is not None)
        try:
            if raw is not None:
                nonce = secrets.token_bytes(12)
                cipher = AES.new(key,AES.MODE_GCM,nonce=nonce,mac_len=16)
                cipher.update(aad)
                ciphertext,tag = cipher.encrypt_and_digest(raw.encode())
                return b64encode(nonce+ciphertext+tag).decode()
            protected = b64decode(config['protected'],validate=True)
            if len(protected) < 28:
                raise ValueError()
            cipher = AES.new(key,AES.MODE_GCM,nonce=protected[:12],mac_len=16)
            cipher.update(aad)
            return cipher.decrypt_and_verify(protected[12:-16],protected[-16:]).decode()
        except (ValueError, KeyError):
            raise DomainError('Token NF-Stock indisponível no cofre desta instalação.',503,'nfstock_token') from None

    def access(self,conn,cid,uid,target=None,write=False):
        require(conn,uid,cid,'system.integrations','create' if write else 'read')
        if write and target:
            require(conn,uid,cid,'fiscal.imports','import')
        config = record(conn,cid,CONFIG,'integration')
        if target:
            target_company(conn,cid,target)
            if target not in config.get('targets',[]):
                raise DomainError('Estabelecimento fora da conexão NF-Stock.',403,'nfstock_target')
        return config

    def public(self,cid,uid):
        with self.db.read(snapshot=True) as conn:
            config = self.access(conn,cid,uid)
            targets = list(establishments(conn,cid))
            states = {target:record(conn,cid,CURSOR,f'{config["connection"]}:{target}')
                      for target in config.get('targets',[])}
            review = [dict(row) for row in conn.execute(
                "SELECT protocol,establishment,filename,state,created FROM intake_batches "
                "WHERE company_id=? AND origin='NF-Stock' AND state IN ('parcial','revisao') "
                "ORDER BY created DESC,protocol DESC LIMIT 30",(cid,))]
            history = [json.loads(row[0]) for row in conn.execute(
                'SELECT result_json FROM operations WHERE company_id=? AND scope=? ORDER BY created_at DESC,key DESC LIMIT 30',
                (cid,HISTORY))]
        return {'crm':config.get('crm',''), 'targets':config.get('targets',[]), 'establishments':targets,
                'token_configured':bool(config.get('protected')), 'interval_minutes':config.get('interval',0),
                'history':history, 'review':review, 'states':{target:{'cursor':item.get('cursor',0),
                    'cursor_text':str(item.get('cursor',0)), 'next_at':item.get('next_at',0)}
                                           for target,item in states.items()}}

    def save(self,cid,uid,payload):
        crm, targets, interval, raw = (payload.get(k) for k in ('crm','targets','interval_minutes','token'))
        if not isinstance(crm,str) or not re.fullmatch(r'[0-9]{1,6}',crm):
            raise DomainError('Informe o código CRM de até seis dígitos.')
        if (not isinstance(targets,list) or not 1<=len(targets)<=100
                or any(not isinstance(t,str) or not re.fullmatch(r'[0-9A-Z]{12}[0-9]{2}',t) for t in targets)
                or len(set(targets))!=len(targets)):
            raise DomainError('Selecione os estabelecimentos autorizados.')
        if type(interval) is not int or interval not in {0,60,360,1440}:
            raise DomainError('Intervalo de sincronização inválido.')
        if raw is not None and (not isinstance(raw,str) or not re.fullmatch(r'[!-~]{0,4096}',raw)):
            raise DomainError('Token NF-Stock inválido.')
        crm = crm.zfill(6)
        with self.db.transaction() as conn:
            old = self.access(conn,cid,uid,write=True)
            if interval:
                require(conn,uid,cid,'fiscal.imports','import')
            for target in targets:
                target_company(conn,cid,target)
            change_account = crm != old.get('crm')
            if (change_account or not old.get('protected')) and not raw:
                raise DomainError('Informe o token correspondente ao código CRM.')
            config = {'connection':secrets.token_hex(16) if change_account else old['connection'],
                      'crm':crm,'targets':targets,'interval':interval,'owner':uid,
                      'revision':secrets.token_hex(16)}
            config['protected'] = self.token(cid,config,raw) if raw else old['protected']
            remember(conn,cid,CONFIG,'integration',config)
            audit(conn,cid,str(uid),'configure','nfstock',config['connection'],{'crm':crm,'targets':targets,'interval':interval})
        return self.public(cid,uid)

    def check(self,cid,uid,target):
        with self.db.read() as conn:
            config = self.access(conn,cid,uid,target,write=True)
            cursor = record(conn,cid,CURSOR,f'{config["connection"]}:{target}').get('cursor',0)
        total, _, _ = parse_page(self.fetch(config['crm'],target,self.token(cid,config),cursor,1,xml=False),1)
        return {'connected':True,'target':target,'available':total}

    def collect(self,cid,uid,target):
        run = secrets.token_hex(16)
        with self.db.transaction() as conn:
            config = self.access(conn,cid,uid,target,write=True)
            state_key = f'{config["connection"]}:{target}'
            state = record(conn,cid,CURSOR,state_key)
            if state.get('lease_until',0)>self.clock():
                raise DomainError('Já existe uma sincronização em andamento.',409,'nfstock_busy')
            if state.get('retry_at',0)>self.clock():
                raise DomainError('Aguarde o intervalo definido na última resposta do NF-Stock.',429,'nfstock_rate_limit')
            cursor = state.get('cursor',0)
            remember(conn,cid,CURSOR,state_key,state|{'lease':run,'lease_until':self.clock()+LEASE})
        report = {'id':run,'target':target,'cursor_before':cursor,'cursor_after':cursor,
                  'scanned':0,'queued':0,'ignored':0,'state':'completed','started_at':now()}
        try:
            token = self.token(cid,config)
            high = cursor
            snapshot = None
            seen = set()
            for page in range(1,MAX_PAGES+1):
                result = self.fetch(config['crm'],target,token,cursor,page)
                total, pages, items = parse_page(result,page)
                if snapshot is None:
                    snapshot = (total,pages)
                if snapshot!=(total,pages) or pages>MAX_PAGES:
                    raise DomainError('O conjunto de páginas mudou ou excede o lote validado. Cursor preservado.',502,'nfstock_pagination')
                prepared = [original(item,cursor) for item in items]
                protocols = {}
                with self.db.transaction() as conn:
                    self.assert_current(conn,cid,uid,target,config,state_key,run)
                    for nsu,raw in prepared:
                        if nsu in seen:
                            raise DomainError('NSU repetido entre páginas do NF-Stock.',502,'nfstock_pagination')
                        seen.add(nsu)
                        high = max(high,nsu)
                        if raw is NO_XML:
                            continue
                        queued = queue_original(conn,cid,'nfstock:'+config['connection'],target,'documental',
                                                'NF-Stock',f'nfstock-{nsu}.xml',raw)
                        protocols[nsu] = queued['protocol']
                report['scanned'] += len(prepared)
                report['queued'] += len(protocols)
                report['ignored'] += len(prepared)-len(protocols)
                if page>=pages:
                    break
            if len(seen) != snapshot[0]:
                raise DomainError('Lote incompleto. Cursor preservado.',502,'nfstock_pagination')
            report['cursor_after'] = high
        except DomainError as exc:
            report.update(state='partial' if report['scanned'] else 'failed',error=exc.code,
                          cursor_after=cursor, detail=exc.detail)
            retry = getattr(exc,'wait',60)
        else:
            retry = 0
        with self.db.transaction() as conn:
            final = record(conn,cid,CURSOR,state_key)
            if final.get('lease')!=run:
                raise DomainError('Sincronização substituída por outra execução.',409,'nfstock_race')
            if report['state']=='completed':
                self.assert_current(conn,cid,uid,target,config,state_key,run)
            when = self.clock()
            report['finished_at'] = now()
            remember(conn,cid,CURSOR,state_key,{'cursor':report['cursor_after'],'next_at':when+(retry or config['interval']*60),
                                               'retry_at':when+retry if retry and report.get('error')=='nfstock_rate_limit' else 0})
            remember(conn,cid,HISTORY,run,report)
            audit(conn,cid,str(uid),report['state'],'nfstock',run,{'target':target,'queued':report['queued']})
        return report

    def reprocess(self,cid,uid,protocol):
        if not isinstance(protocol,str) or not re.fullmatch(r'[a-f0-9]{32}',protocol):
            raise DomainError('Protocolo NF-Stock inválido.')
        with self.db.transaction() as conn:
            batch = conn.execute(
                "SELECT establishment,state FROM intake_batches WHERE company_id=? AND protocol=? AND origin='NF-Stock'",
                (cid,protocol)).fetchone()
            if not batch:
                raise DomainError('Protocolo NF-Stock não encontrado.',404,'not_found')
            self.access(conn,cid,uid,batch['establishment'],write=True)
            if batch['state'] not in {'parcial','revisao'}:
                raise DomainError('Somente protocolos pendentes de conferência podem voltar à fila.',409,'nfstock_reprocess')
            audit(conn,cid,str(uid),'reprocess','nfstock',protocol,{'prior_state':batch['state']})
            return requeue(conn,protocol)

    def assert_current(self,conn,cid,uid,target,config,state_key,run):
        if (self.access(conn,cid,uid,target,write=True).get('revision') != config['revision']
                or record(conn,cid,CURSOR,state_key).get('lease') != run):
            raise DomainError('A configuração mudou durante a sincronização. Cursor preservado.',409,'nfstock_race')

    def due(self):
        with self.db.read(snapshot=True) as conn:
            tasks = []
            for row in conn.execute('SELECT company_id,result_json FROM operations WHERE scope=?',(CONFIG,)):
                config = json.loads(row['result_json'])
                if not config['interval']:
                    continue
                cid = row['company_id']
                for target in config['targets']:
                    status = record(conn,cid,CURSOR,f'{config["connection"]}:{target}')
                    if max(status.get('next_at',0),status.get('lease_until',0))<=self.clock():
                        tasks.append((cid,config['owner'],target))
            return tasks

    async def run(self):
        while True:
            try:
                for item in await asyncio.to_thread(self.due):
                    try:
                        await asyncio.to_thread(self.collect,*item)
                    except DomainError:
                        continue
            except Exception as exc:
                LOGGER.warning('Agendamento NF-Stock indisponível: %s', type(exc).__name__)
            await asyncio.sleep(60)


def register(app, db):
    service = app.state.nfstock = NFStock(db)
    base = '/api/companies/{cid}/integrations/nfstock'

    @app.get(base)
    def status(cid: int, request: Request):
        return service.public(cid,request.state.session['user']['id'])

    @app.post(base+'/settings')
    def settings(cid: int, request: Request, payload: dict = Body(...)):
        return service.save(cid,request.state.session['user']['id'],payload)

    @app.post(base+'/check')
    def check(cid: int, request: Request, payload: dict = Body(...)):
        return service.check(cid,request.state.session['user']['id'],target_input(payload))

    @app.post(base+'/reprocess')
    def reprocess(cid: int, request: Request, payload: dict = Body(...)):
        return service.reprocess(cid,request.state.session['user']['id'],payload.get('protocol'))

    @app.post(base+'/sync')
    def sync(cid: int, request: Request, payload: dict = Body(...)):
        return service.collect(cid,request.state.session['user']['id'],target_input(payload))


def target_input(payload):
    target = payload.get('target')
    if not isinstance(target,str) or not re.fullmatch(r'[0-9A-Z]{12}[0-9]{2}',target):
        raise DomainError('Selecione um estabelecimento.')
    return target
