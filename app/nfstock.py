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
from .nfstock_download import HOST, LIMIT, download_xml, rate_limit, unpack_xml
from .permissions import require
from .reception_configuration import target_company
from .reception_vault import CompanyA1Vault
from .service_register import establishments

CONFIG, CURSOR, HISTORY = 'nfstock-config-v1', 'nfstock-cursor-v1', 'nfstock-history-v1'
GLOBAL = 'nfstock-global-v1'
RATE = 'nfstock-rate-v1'
INTERVALS = {0, 10, 15, 30, 60, 360, 1440}
PAGE_SIZE, PAGES_PER_PASS = 25, 6
LEASE = 15 * 60
MODELS = {'55', '65', '57', '59', 'CFE', 'SAT', 'NFE', 'NFCE', 'CTE', 'NFSE'}
ROOTS = {'{http://www.sped.fazenda.gov.br/nfse}NFSe','{http://www.portalfiscal.inf.br/nfe}nfeProc',
         '{http://www.portalfiscal.inf.br/nfe}procEventoNFe',
         '{http://www.portalfiscal.inf.br/cte}cteProc',
         '{http://www.portalfiscal.inf.br/cte}procEventoCTe','{http://www.sped.fazenda.gov.br/nfse}evento'}
NO_XML = object()
LOGGER = logging.getLogger(__name__)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_page(crm, target, token, cursor, page, *, xml=True, size=None):
    url = f'{HOST}/api/v1/{crm}/{target}/documentos/{cursor}/novos?'
    filters = {'Tamanho': size or (PAGE_SIZE if xml else 1), 'Pagina': page, 'Xml': str(xml).lower()}
    return fetch_json(url + urlencode(filters), token)


def fetch_json(url, token, *, missing_ok=False):
    request = RemoteRequest(url, headers={'Accept': 'application/json', 'Authorization': f'Bearer {token}'})
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            raw = response.read(LIMIT + 1)
    except HTTPError as exc:
        if missing_ok and exc.code == 404:
            return None
        if exc.code == 429:
            raise rate_limit(exc.headers.get('Retry-After')) from None
        if exc.code in (401,403):
            raise DomainError('NF-Stock recusou o token ou o acesso ao estabelecimento.',422,'nfstock_access') from None
        if 400 <= exc.code < 500 and exc.code != 408:
            raise DomainError('O NF-Stock recusou os parâmetros desta consulta.',502,'nfstock_contract') from None
        raise DomainError('MS-Exportação respondeu com erro.',502,'nfstock_remote') from None
    except (OSError, TimeoutError):
        raise DomainError('MS-Exportação indisponível ou tempo de consulta excedido.',504,'nfstock_timeout') from None
    try:
        if len(raw) > LIMIT:
            raise DomainError('O lote excedeu o limite de transferência do NF-Stock.',502,'nfstock_payload_size')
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
    return nsu, xml_content(item)


def has_xml(document):
    raw = document.get('xml') if isinstance(document,dict) else None
    return isinstance(raw,(str,bytes)) and bool(raw.strip())


def municipal_xml(root):
    # Different cities wrap NFS-e in their own schema. Error and HTML pages are not originals.
    if root.tag.startswith('{http://www.portalfiscal.inf.br/'):
        return False
    fiscal_nodes = {'nfse', 'infnfse', 'compnfse', 'notafiscal', 'notafiscalservico', 'nfe'}
    return any(node.tag.rsplit('}', 1)[-1].lower() in fiscal_nodes for node in root.iter()) and (
        root.tag.rsplit('}', 1)[-1].lower() not in {'html', 'error', 'erro', 'fault', 'envelope'})


def xml_content(item):
    raw = item.get('xml')
    model = str(item.get('modelo','')).replace('-','').upper()
    if not isinstance(raw, (str,bytes)) or not raw.strip():
        if model and model not in MODELS:
            return NO_XML
        raise DomainError('Documento sem XML no NF-Stock. A sincronização pode ser retomada.',502,'nfstock_missing_xml')
    try:
        if isinstance(raw,str):
            if raw.lstrip('\ufeff \t\r\n').startswith('<'):
                decl = re.match(r"""<\?xml\s+[^?]*?encoding\s*=\s*['"]([a-zA-Z0-9._-]+)['"]""",raw.lstrip('\ufeff'))
                raw = raw.encode(decl.group(1) if decl else 'utf-8')
            else:
                raw = b64decode(b''.join(raw.encode('ascii').split()),validate=True)
        raw = unpack_xml(raw)
        root = _xml_tree(raw)
    except (ValueError, UnicodeError, LookupError):
        raise DomainError('XML inválido entregue pelo NF-Stock.',502,'nfstock_invalid_xml') from None
    key = item.get('chave')
    if isinstance(key,str) and key:
        refs = []
        for tag,prefix in (('infNFe','NFe'),('infCte','CTe'),('infNFSe','NFS'),('infCFe','CFe')):
            node = root.find('.//{*}'+tag)
            if node is not None and (node.get('Id') or '').startswith(prefix):
                refs.append(node.get('Id')[len(prefix):])
        if root.tag.endswith(('}procEventoNFe','}procEventoCTe','}evento')):
            refs.extend(n.text for tag in ('chNFe','chCTe','chNFSe') for n in root.iterfind('.//{*}'+tag))
        if any(ref!=key for ref in refs):
            raise DomainError('A chave do XML recebido diverge da referência no NF-Stock.',422,'nfstock_invalid_xml')
    fiscal_root = root.tag.rsplit('}',1)[-1]
    if (root.tag in ROOTS or root.tag in {'{http://www.portalfiscal.inf.br/nfe}NFe',
            '{http://www.portalfiscal.inf.br/cte}CTe', '{http://www.portalfiscal.inf.br/cte}cteOSProc'}
            or (fiscal_root in {'CFe','CFeCanc'} and model in {'CFE','59','SAT',''})
            or (model == 'NFSE' and municipal_xml(root))):
        return raw
    if model in MODELS:
        raise DomainError('O arquivo recebido não contém o XML fiscal esperado.',502,'nfstock_invalid_xml')
    return NO_XML


def sync_status(state,clock):
    progress = state.get('progress') or {}
    latest = state.get('last_full') or {}
    if not progress and not state.get('full_requested') and not latest:
        return None
    if progress or state.get('full_requested'):
        status = ('paused' if state.get('paused') else 'waiting' if state.get('next_at',0)>clock and state.get('failed')
                  else 'running' if state.get('lease_until',0)>clock else 'queued')
        return {'state':status,'mode':progress.get('mode','full'),'scanned':progress.get('scanned',0),
                'available':(progress.get('snapshot') or [None])[0],'queued':progress.get('queued',0),
                'new':progress.get('new',0),'ignored':progress.get('ignored',0),'detail':state.get('detail','')}
    return {k:latest.get(k) for k in ('mode','state','scanned','queued','new','available','ignored','finished_at')}


def record(conn,cid,scope,key):
    row = conn.execute('SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?',
                       (cid,scope,key)).fetchone()
    return json.loads(row[0]) if row else {}


def remember(conn,cid,scope,key,data):
    conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key)
        DO UPDATE SET request_hash=excluded.request_hash,result_json=excluded.result_json""",
        (cid,scope,key,digest(data),pack(data),now()))


def metadata(conn, key):
    row = conn.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def write_metadata(conn, key, data):
    conn.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                 (key,pack(data)))


class NFStock:
    def __init__(self, db, fetch=fetch_page, clock=time.time, vault=None):
        self.db, self.fetch, self.clock = db, fetch, clock
        self.vault = vault or CompanyA1Vault(db)
        from .nfstock_ranges import RangeJobs
        self.ranges = RangeJobs(self)
        self.fetch_xml = download_xml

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

    def global_public(self,uid):
        with self.db.read() as conn:
            require(conn,uid,None,admin=True)
            return self.global_fields(metadata(conn,GLOBAL))

    @staticmethod
    def global_fields(data):
        return {'configured':bool(data.get('protected')), 'enabled':data.get('enabled',False),
                'crm':data.get('crm',''), 'interval_minutes':data.get('interval',60),
                'default_active':data.get('default_active',True), 'revision':data.get('revision','')}

    def global_save(self,uid,payload):
        crm, interval, raw = (payload.get(k) for k in ('crm','interval_minutes','token'))
        enabled, default = (payload.get(k) for k in ('enabled','default_active'))
        if not isinstance(crm,str) or not re.fullmatch(r'[0-9]{1,6}',crm):
            raise DomainError('Informe o código CRM de até seis dígitos.')
        if type(interval) is not int or interval not in INTERVALS or type(enabled) is not bool or type(default) is not bool:
            raise DomainError('Parâmetros globais inválidos.')
        if not isinstance(raw,str) or not re.fullmatch(r'[!-~]{0,4096}',raw):
            raise DomainError('Token NF-Stock inválido.')
        crm = crm.zfill(6)
        with self.db.transaction() as conn:
            require(conn,uid,None,admin=True)
            # Insert once and lock the row before reading it, including on PostgreSQL.
            conn.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO NOTHING',(GLOBAL,'{}'))
            conn.execute('UPDATE meta SET value=value WHERE key=?',(GLOBAL,))
            old = metadata(conn,GLOBAL)
            if old.get('revision','') != payload.get('revision',''):
                raise DomainError('Configuração global alterada. Atualize antes de salvar.',409,'stale_version')
            if crm != old.get('crm') and not raw:
                raise DomainError('Informe o token correspondente ao código CRM.')
            data = {'connection':old['connection'] if crm==old.get('crm') else secrets.token_hex(16),
                    'crm':crm,'interval':interval,'enabled':enabled,'default_active':default,
                    'revision':secrets.token_hex(16)}
            data['protected'] = self.token('global',data,raw) if raw else old['protected']
            write_metadata(conn,GLOBAL,data)
            audit(conn,None,str(uid),'configure','nfstock_global',data['connection'],self.global_fields(data))
        return self.global_fields(data)

    @staticmethod
    def effective(local, global_cfg):
        personal = not global_cfg or (local.get('credential_mode') == 'company' and local.get('office_reviewed'))
        compatible = personal or local.get('crm') == global_cfg['crm']
        linked = bool(local.get('protected')) if personal else (
            compatible and local.get('global_link') == global_cfg['connection'])
        enabled = linked and local.get('enabled', True) and bool(local.get('targets'))
        override = local.get('interval_override')
        interval = local.get('interval', 0) if not global_cfg else (
            global_cfg['interval'] if override is None else override)
        return {
            **(local if compatible else {}),
            'connection': local.get('connection') if compatible else global_cfg['connection'],
            'crm': local.get('crm', '') if personal else global_cfg['crm'],
            'global': global_cfg, 'credential_mode': 'company' if personal else 'office',
            'interval': interval, 'interval_override': override,
            'targets': local.get('targets', []) if compatible else [],
            'enabled': enabled and global_cfg.get('enabled', True),
            'company_linked': linked, 'company_enabled': enabled,
            'revision': [local.get('revision', ''), global_cfg.get('revision', '')],
        }

    def remote(self,config,target,cursor=None,page=None,*,xml=True,lookup=None):
        with self.db.transaction() as conn:
            conn.execute('UPDATE meta SET value=value WHERE key=?',(GLOBAL,))
            current = self.effective(record(conn,config['cid'],CONFIG,'integration'),metadata(conn,GLOBAL))
            if current.get('revision') != config['revision'] or not current.get('enabled'):
                raise DomainError('Conexão global alterada. Retome a sincronização.',409,'nfstock_race')
            key = RATE + ':' + config['crm']
            conn.execute("INSERT INTO meta(key,value) VALUES(?,'{}') ON CONFLICT DO NOTHING",(key,))
            conn.execute('UPDATE meta SET value=value WHERE key=?',(key,))
            budget = metadata(conn,key)
            t = self.clock()
            entries = [v for v in budget.get('requests',[]) if v > t-60]
            until = max(budget.get('retry_at',0), entries[0]+60 if len(entries)>=80 else 0)
            if until > t:
                error = DomainError('Limite de consultas da conta NF-Stock. Aguarde para retomar.',429,'nfstock_rate_limit')
                error.wait = max(1,int(until-t)+1)
                raise error
            write_metadata(conn,key,budget|{'requests':entries+[t]})
        try:
            personal = config['credential_mode'] == 'company'
            token = self.token(config['cid'], config) if personal else self.token('global', config['global'])
            if lookup is not None:
                return lookup(config['crm'], target, token)
            return self.fetch(config['crm'], target, token, cursor, page, xml=xml)
        except DomainError as error:
            if error.status == 429:
                with self.db.transaction() as conn:
                    conn.execute('UPDATE meta SET value=value WHERE key=?',(GLOBAL,))
                    conn.execute('UPDATE meta SET value=value WHERE key=?',(key,))
                    budget = metadata(conn,key)
                    write_metadata(conn,key,budget|{'retry_at':max(budget.get('retry_at',0),self.clock()+getattr(error,'wait',60))})
            raise

    def hydrate(self, config, target, document):
        if not isinstance(document,dict) or has_xml(document) or not document.get('url_download'):
            return document
        raw = self.remote(config,target,lookup=lambda crm,t,token:
                          self.fetch_xml(document['url_download'],crm,t,token))
        return document | {'xml':raw}

    def listed_original(self, config, target, item, cursor):
        if not isinstance(item,dict) or type(item.get('nsu')) is not int:
            return original(item,cursor)
        try:
            document = self.hydrate(config,target,item)
            if has_xml(document):
                return original(document,cursor)
        except DomainError as exc:
            if exc.code != 'nfstock_link':
                raise
        nsu = item['nsu']
        detail = self.remote(config,target,lookup=lambda crm,t,token: self.ranges.fetch_nsu(crm,t,token,nsu))
        if detail is None:
            return original(item,cursor)
        if not isinstance(detail,dict) or detail.get('nsu') != nsu or (
                item.get('chave') and detail.get('chave') != item['chave']):
            raise DomainError('O documento devolvido diverge do NSU solicitado.',502,'nfstock_contract')
        return original(self.hydrate(config,target,detail),cursor)

    def collection_page(self, config, target, progress):
        start, page = progress['start'], progress['page']
        if not progress.get('references_only'):
            try:
                return self.remote(config,target,start,page)
            except DomainError as exc:
                if exc.code != 'nfstock_payload_size':
                    raise
        # Keep the page width fixed when retrieving the XML of large documents individually.
        progress['references_only'] = True
        return self.remote(config,target,lookup=lambda crm,t,token:
                           self.fetch(crm,t,token,start,page,xml=False,size=PAGE_SIZE))

    def access(self,conn,cid,uid,target=None,write=False,*,require_enabled=False):
        require(conn,uid,cid,'system.integrations','create' if write else 'read')
        if write and target:
            require(conn,uid,cid,'fiscal.imports','import')
        config = self.effective(record(conn,cid,CONFIG,'integration'),metadata(conn,GLOBAL))
        if target:
            target_company(conn,cid,target)
            if target not in config.get('targets',[]):
                raise DomainError('Estabelecimento fora da conexão NF-Stock.',403,'nfstock_target')
        if require_enabled and not config['enabled']:
            raise DomainError('Revise os CNPJs e habilite a conexão da empresa.',409,'nfstock_disabled')
        return config|{'cid':cid}

    def public(self,cid,uid):
        with self.db.read(snapshot=True) as conn:
            config = self.access(conn,cid,uid)
            targets = list(establishments(conn,cid))
            states = {target:record(conn,cid,CURSOR,f'{config["connection"]}:{target}')
                      for target in config.get('targets',[])}
            ranges = self.ranges.list(conn,cid)
            review = [dict(row) for row in conn.execute(
                "SELECT protocol,establishment,filename,state,created FROM intake_batches "
                "WHERE company_id=? AND origin='NF-Stock' AND state IN ('parcial','revisao') "
                "ORDER BY created DESC,protocol DESC LIMIT 30",(cid,))]
            history = [json.loads(row[0]) for row in conn.execute(
                'SELECT result_json FROM operations WHERE company_id=? AND scope=? ORDER BY created_at DESC,key DESC LIMIT 30',
                (cid,HISTORY))]
        return {'ranges':ranges,'crm':config.get('crm',''), 'targets':config.get('targets',[]), 'establishments':targets,
                'token_configured':bool(config.get('protected') or config.get('global')),
                'credential_mode':config['credential_mode'], 'interval_override':config['interval_override'],
                'local_token_configured':bool(config.get('protected')), 'revision':config['revision'],
                'office_interval':config['global'].get('interval',60),
                'global_mode':bool(config.get('global')), 'global_enabled':config.get('global',{}).get('enabled',False),
                'company_linked':config.get('company_linked',False),
                'company_enabled':config.get('company_enabled',False),
                'default_active':config.get('global',{}).get('default_active',True), 'interval_minutes':config.get('interval',0),
                'history':[item|{'cursor_after_text':str(item['cursor_after'])} for item in history], 'review':review, 'states':{target:{'cursor':item.get('cursor',0),
                    'cursor_text':str(item.get('cursor',0)), 'next_at':item.get('next_at',0),
                    'sync':sync_status(item,self.clock())}
                                           for target,item in states.items()}}

    def save(self,cid,uid,payload):
        with self.db.transaction() as conn:
            require(conn,uid,cid,'system.integrations','create')
            conn.execute('UPDATE meta SET value=value WHERE key=?',(GLOBAL,))
            global_cfg = metadata(conn,GLOBAL)
            old = record(conn,cid,CONFIG,'integration')
            effective = self.effective(old, global_cfg)
            if 'revision' in payload and payload['revision'] != effective['revision']:
                raise DomainError('Os parâmetros mudaram. Atualize antes de salvar.',409,'stale_version')
            mode = payload.get('credential_mode', effective['credential_mode'])
            if mode not in ('office','company') or (mode == 'office' and not global_cfg):
                raise DomainError('Selecione uma conexão disponível.')
            targets = payload.get('targets')
            enabled = payload.get('enabled', True if not global_cfg else None)
            if (type(enabled) is not bool or not isinstance(targets,list) or len(targets)>100
                    or (enabled and not targets)
                    or any(not isinstance(t,str) or not re.fullmatch(r'[0-9A-Z]{12}[0-9]{2}',t) for t in targets)
                    or len(set(targets))!=len(targets)):
                raise DomainError('Selecione os estabelecimentos autorizados.')
            for target in targets:
                target_company(conn,cid,target)
            override = payload.get('interval_override', old.get('interval_override'))
            if override is not None and (type(override) is not int or override not in INTERVALS):
                raise DomainError('Intervalo da empresa inválido.')
            if global_cfg:
                if 'interval_minutes' in payload or (mode == 'office' and ('crm' in payload or 'token' in payload)):
                    raise DomainError('Use os parâmetros do escritório ou selecione uma conexão própria.',409,'nfstock_global')
                interval = global_cfg['interval'] if override is None else override
            else:
                interval = payload.get('interval_minutes')
                if type(interval) is not int or interval not in INTERVALS:
                    raise DomainError('Intervalo de sincronização inválido.')
            if enabled and (global_cfg or interval):
                require(conn,uid,cid,'fiscal.imports','import')
            crm = global_cfg['crm'] if mode == 'office' else payload.get('crm')
            if not isinstance(crm,str) or not re.fullmatch(r'[0-9]{1,6}',crm):
                raise DomainError('Informe o código CRM de até seis dígitos.')
            crm = crm.zfill(6)
            if old and old.get('crm') != crm:
                remember(conn,cid,CONFIG,'legacy-crm:'+old['crm'],old)
                old = record(conn,cid,CONFIG,'legacy-crm:'+crm)
            connection = old.get('connection') or (global_cfg['connection'] if mode == 'office' else secrets.token_hex(16))
            local = old | {'connection':connection,'crm':crm,'credential_mode':mode,'targets':targets,
                           'enabled':enabled,'owner':uid,'office_reviewed':bool(global_cfg),'global_link':global_cfg.get('connection') if mode=='office' else None,
                           'interval':interval,'interval_override':override,'revision':secrets.token_hex(16)}
            if mode == 'company':
                raw = payload.get('token', '')
                if not isinstance(raw,str) or not re.fullmatch(r'[!-~]{0,4096}',raw):
                    raise DomainError('Token NF-Stock inválido.')
                if raw:
                    local['protected'] = self.token(cid,local,raw)
                elif not local.get('protected'):
                    raise DomainError('Informe o token correspondente ao código CRM.')
            remember(conn,cid,CONFIG,'integration',local)
            audit(conn,cid,str(uid),'configure','nfstock',connection,
                  {'targets':targets,'enabled':enabled,'mode':mode,'interval':interval,'crm':crm})
        return self.public(cid,uid)

    def check(self,cid,uid,target):
        with self.db.read() as conn:
            config = self.access(conn,cid,uid,target,write=True,require_enabled=True)
            cursor = record(conn,cid,CURSOR,f'{config["connection"]}:{target}').get('cursor',0)
        total, _, _ = parse_page(self.remote(config,target,cursor,1,xml=False),1)
        return {'connected':True,'target':target,'available':total}

    @staticmethod
    def lock_company(conn,cid):
        conn.execute('UPDATE meta SET value=value WHERE key=?',(GLOBAL,))
        conn.execute("UPDATE operations SET request_hash=request_hash WHERE company_id=? AND scope=? AND key='integration'",
                     (cid,CONFIG))

    def start_full(self,cid,uid):
        with self.db.transaction() as conn:
            self.lock_company(conn,cid)
            config = self.access(conn,cid,uid,write=True,require_enabled=True)
            for target in config['targets']:
                self.access(conn,cid,uid,target,write=True,require_enabled=True)
                key = f'{config["connection"]}:{target}'
                state = record(conn,cid,CURSOR,key)
                progress = state.get('progress',{})
                if progress.get('mode') != 'full':
                    state['full_requested'] = True
                state.update(requester=uid, paused=False, next_at=0)
                remember(conn,cid,CURSOR,key,state)
            audit(conn,cid,str(uid),'start','nfstock-full',config['connection'],{'targets':config['targets']})
            return {'state':'queued','targets':config['targets']}

    def page_segments(self, config, target, items, cursor):
        # Batch inline XMLs. Commit before and after each separate HTTP download.
        batch = []
        for item in items:
            fetch_needed = isinstance(item,dict) and not has_xml(item)
            if fetch_needed and batch:
                yield batch
                batch = []
            batch.append(self.listed_original(config,target,item,cursor))
            if fetch_needed:
                yield batch
                batch = []
        if batch or not items:
            yield batch

    @staticmethod
    def store_originals(conn, config, target, scope, prepared, high):
        queued = added_xml = 0
        cid = config['cid']
        for nsu,raw in prepared:
            added = conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                VALUES(?,?,?,'','{}',?) ON CONFLICT DO NOTHING""",(cid,scope,str(nsu),now()))
            if added.rowcount != 1:
                raise DomainError('NSU repetido na paginação. A coleta será reconferida.',502,'nfstock_pagination')
            high = max(high,nsu)
            if raw is not NO_XML:
                batch = queue_original(conn,cid,'nfstock:'+config['connection'],target,'documental',
                                       'NF-Stock',f'nfstock-{nsu}.xml',raw,report_new=True)
                queued += 1
                added_xml += batch['new']
        return queued,added_xml,high

    def collect(self,cid,uid,target):
        run = secrets.token_hex(16)
        with self.db.transaction() as conn:
            self.lock_company(conn,cid)
            config = self.access(conn,cid,uid,target,write=True,require_enabled=True)
            state_key = f'{config["connection"]}:{target}'
            state = record(conn,cid,CURSOR,state_key)
            if state.get('lease_until',0)>self.clock():
                raise DomainError('Já existe uma sincronização em andamento.',409,'nfstock_busy')
            if state.get('retry_at',0)>self.clock():
                raise DomainError('Aguarde o intervalo definido na última resposta do NF-Stock.',429,'nfstock_rate_limit')
            cursor = state.get('cursor',0)
            progress = state.get('progress')
            if state.get('full_requested') and progress and progress['mode']!='full':
                conn.execute('DELETE FROM operations WHERE company_id=? AND scope=?',(cid,'nfstock-scan:'+state_key))
                progress = None
            if not progress:
                full = state.pop('full_requested',False)
                progress = dict(mode='full' if full else 'incremental', start=0 if full else cursor,
                                page=1, snapshot=None, high=cursor, scanned=0, queued=0, ignored=0)
            state.update(progress=progress,lease=run,lease_until=self.clock()+LEASE,paused=False)
            remember(conn,cid,CURSOR,state_key,state)
        scope = 'nfstock-scan:'+state_key
        report = dict(id=run,target=target,cursor_before=cursor,cursor_after=cursor,
                      mode=progress['mode'],state='continuing',started_at=now())
        retry = 0
        try:
            for _ in range(PAGES_PER_PASS):
                page = progress['page']
                if progress['snapshot'] and page > max(1,progress['snapshot'][1]):
                    if progress['scanned'] != progress['snapshot'][0]:
                        raise DomainError('Listagem incompleta. A coleta será reconferida.',502,'nfstock_pagination')
                    report.update(state='completed',cursor_after=progress['high'])
                    break
                result = self.collection_page(config,target,progress)
                total, pages, items = parse_page(result,page)
                previous = progress['snapshot']
                if previous and (total < previous[0] or pages < previous[1] or (total==previous[0] and pages!=previous[1])):
                    raise DomainError('A paginação mudou. A coleta será reconferida desde o NSU confirmado.',502,'nfstock_pagination')
                prefix = progress.get('prefix',[])
                nsus = [item.get('nsu') if isinstance(item,dict) else None for item in items]
                # /novos is exclusive. A repeated starting NSU is not proof of a new
                # document and must not be counted or move the confirmed checkpoint.
                if any(type(nsu) is not int or not progress['start'] < nsu < 2**63 for nsu in nsus):
                    raise DomainError('O NF-Stock retornou NSU fora da consulta de novidades. A coleta será reconferida.',502,'nfstock_pagination')
                if nsus[:len(prefix)] != prefix:
                    raise DomainError('A página mudou durante o download dos XMLs.',502,'nfstock_pagination')
                for prepared in self.page_segments(config,target,items[len(prefix):],progress['start']):
                    prefix = prefix+[nsu for nsu,_ in prepared]
                    complete_page = len(prefix)==len(items)
                    with self.db.transaction() as conn:
                        self.assert_current(conn,cid,uid,target,config,state_key,run)
                        queued,added_xml,high = self.store_originals(conn,config,target,scope,prepared,progress['high'])
                        progress = progress | dict(page=page+int(complete_page),snapshot=[total,pages],high=high,
                            scanned=progress['scanned']+len(prepared),queued=progress['queued']+queued,
                            new=progress.get('new',0)+added_xml,ignored=progress['ignored']+len(prepared)-queued,
                            prefix=[] if complete_page else prefix)
                        state = record(conn,cid,CURSOR,state_key)
                        remember(conn,cid,CURSOR,state_key,state|{'progress':progress,'lease_until':self.clock()+LEASE})
                if page >= pages:
                    if progress['scanned'] != total:
                        raise DomainError('Listagem incompleta. A coleta será reconferida.',502,'nfstock_pagination')
                    report.update(state='completed',cursor_after=high)
                    break
        except DomainError as exc:
            report.update(state='partial' if progress['scanned'] else 'failed',error=exc.code,detail=exc.detail)
            retry = getattr(exc,'wait',60)
        with self.db.transaction() as conn:
            self.lock_company(conn,cid)
            final = record(conn,cid,CURSOR,state_key)
            if final.get('lease') != run:
                raise DomainError('Sincronização substituída por outra execução.',409,'nfstock_race')
            if report['state']=='completed':
                try:
                    self.assert_current(conn,cid,uid,target,config,state_key,run)
                except DomainError as exc:
                    report.update(state='partial' if progress['scanned'] else 'failed',error=exc.code,
                                  cursor_after=cursor,detail=exc.detail)
                    retry = 60
            when = self.clock()
            report.update(finished_at=now(),scanned=progress['scanned'],queued=progress['queued'],new=progress.get('new',0),
                          ignored=progress['ignored'],available=(progress['snapshot'] or [0])[0])
            error = report.get('error')
            if report['state']=='completed' or error=='nfstock_pagination':
                final.pop('progress',None)
                conn.execute('DELETE FROM operations WHERE company_id=? AND scope=?',(cid,scope))
                if progress['mode']=='full':
                    if error:
                        final['full_requested'] = True
                    else:
                        final['last_full'] = report
            final.update(cursor=report['cursor_after'],lease='',lease_until=0,last_attempt_at=when,
                         failed=bool(retry),retry_at=when+retry if error=='nfstock_rate_limit' else 0,
                         next_at=when+(retry or (config['interval']*60 if report['state']=='completed' else 0)),
                         paused=bool(error and error not in {'nfstock_rate_limit','nfstock_timeout','nfstock_remote','nfstock_pagination'}),
                         detail=report.get('detail',''))
            remember(conn,cid,CURSOR,state_key,final)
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
        self.lock_company(conn,cid)
        if (self.access(conn,cid,uid,target,write=True,require_enabled=True).get('revision') != config['revision']
                or record(conn,cid,CURSOR,state_key).get('lease') != run):
            raise DomainError('A configuração mudou durante a sincronização. Cursor preservado.',409,'nfstock_race')

    def due(self):
        with self.db.read(snapshot=True) as conn:
            tasks = []
            global_cfg = metadata(conn,GLOBAL)
            cooldowns = {}
            for row in conn.execute("SELECT company_id,result_json FROM operations WHERE scope=? AND key='integration'",(CONFIG,)):
                config = self.effective(json.loads(row['result_json']),global_cfg)
                if not config.get('enabled',True):
                    continue
                crm = config['crm']
                if crm not in cooldowns:
                    cooldowns[crm] = metadata(conn,RATE+':'+crm).get('retry_at',0)
                if cooldowns[crm] > self.clock():
                    continue
                cid = row['company_id']
                for target in config['targets']:
                    status = record(conn,cid,CURSOR,f'{config["connection"]}:{target}')
                    next_at = status.get('next_at',0)
                    active = bool(status.get('progress') or status.get('full_requested'))
                    if status.get('paused') or (not active and not config['interval']):
                        continue
                    if active and status.get('full_requested') and not status.get('progress') and not status.get('failed'):
                        next_at = 0
                    if not active and 'last_attempt_at' in status and not status.get('failed'):
                        next_at = status['last_attempt_at'] + config['interval']*60
                    if max(next_at,status.get('retry_at',0),status.get('lease_until',0))<=self.clock():
                        actor = status.get('requester',config['owner']) if active else config['owner']
                        tasks.append((cid,actor,target))
            return tasks

    async def run(self):
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.ranges.run())
            tasks.create_task(self.run_incremental())

    async def run_incremental(self):
        while True:
            tasks = []
            try:
                tasks = await asyncio.to_thread(self.due)
                for item in tasks:
                    try:
                        await asyncio.to_thread(self.collect,*item)
                    except DomainError:
                        continue
            except Exception as exc:
                LOGGER.warning('Agendamento NF-Stock indisponível: %s', type(exc).__name__)
            await asyncio.sleep(5 if tasks else 30)


def register(app, db):
    service = app.state.nfstock = NFStock(db)
    base = '/api/companies/{cid}/integrations/nfstock'

    from .nfstock_archives import register as register_archives
    register_archives(app,service,base)

    @app.get('/api/nfstock-global')
    def global_status(request: Request):
        return service.global_public(request.state.session['user']['id'])

    @app.post('/api/nfstock-global')
    def global_settings(request: Request, payload: dict = Body(...)):
        return service.global_save(request.state.session['user']['id'],payload)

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

    @app.get(base+'/ranges')
    def range_status(cid: int, request: Request):
        with db.read() as conn:
            service.access(conn,cid,request.state.session['user']['id'])
            return service.ranges.list(conn,cid)

    @app.post(base+'/ranges', status_code=202)
    def range_start(cid: int, request: Request, payload: dict = Body(...)):
        return service.ranges.start(cid, request.state.session['user']['id'], target_input(payload), payload)

    @app.post(base+'/ranges/{job_id}/{action}')
    def range_action(cid: int, job_id: str, action: str, request: Request, payload: dict = Body(...)):
        return service.ranges.change(cid, request.state.session['user']['id'], target_input(payload), job_id, action)

    @app.post(base+'/sync-all', status_code=202)
    def sync_all(cid: int, request: Request):
        return service.start_full(cid,request.state.session['user']['id'])

    @app.post(base+'/sync')
    def sync(cid: int, request: Request, payload: dict = Body(...)):
        return service.collect(cid,request.state.session['user']['id'],target_input(payload))


def target_input(payload):
    target = payload.get('target')
    if not isinstance(target,str) or not re.fullmatch(r'[0-9A-Z]{12}[0-9]{2}',target):
        raise DomainError('Selecione um estabelecimento.')
    return target
