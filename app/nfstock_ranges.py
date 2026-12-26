"""On-demand NF-Stock searches with a checkpoint independent of the daily NSU."""
import asyncio
from collections import OrderedDict
from datetime import date, timedelta
import json
import logging
import re
import secrets
from threading import Lock
from urllib.parse import urlencode

from .core import DomainError, audit, digest, now
from .importers import _xml_tree
from .intake import queue_original
from .nfstock_archives import ARCHIVES, MEMBERS, remember_member
from .nfstock import HOST, NO_XML, PAGE_SIZE, fetch_json, municipal_xml, original, parse_page, record, remember, xml_content

SCOPE = 'nfstock-range-v1'
ACTIVE = 'nfstock-range-active:'
MODELS = ('nfe', 'nfce', 'cte', 'nfse')
LOG = logging.getLogger(__name__)


def interval(payload):
    mode = payload.get('mode')
    start, end = payload.get('start'), payload.get('end')
    if not isinstance(start, str) or not isinstance(end, str):
        raise DomainError('Informe o início e o fim do intervalo.', 422)
    if mode == 'dates':
        try:
            a, b = date.fromisoformat(start), date.fromisoformat(end)
            if start != a.isoformat() or end != b.isoformat() or a > b:
                raise ValueError
        except ValueError:
            raise DomainError('Informe datas de emissão válidas em ordem cronológica.', 422) from None
    elif mode == 'nsu':
        if not all(re.fullmatch('[0-9]{1,19}', v) for v in (start, end)) or not 1 <= int(start) <= int(end) < 2**63:
            raise DomainError('Informe NSUs positivos em ordem crescente (até 9223372036854775807).', 422)
        start, end = str(int(start)), str(int(end))
    else:
        raise DomainError('Selecione período de emissão ou intervalo de NSU.', 422)
    return mode, start, end


def window_end(start, end):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return (a + timedelta(days=min(89, (b-a).days))).isoformat()


def period_page(crm, target, token, job):
    model = MODELS[job['model']]
    query = urlencode({'DataInicial': job['position'], 'DataFinal': window_end(job['position'], job['end']),
                       'Participacao' if model == 'cte' else 'Tipo': 'Todas', 'Status': 'Todos',
                       'Tamanho': PAGE_SIZE, 'Pagina': job['page']})
    return fetch_json(f'{HOST}/api/v1/{crm}/{target}/{model}?{query}', token)


def by_key(crm, target, token, key):
    result = fetch_json(f'{HOST}/api/v1/{crm}/{target}/documentos/{key}/chave?Xml=true', token, missing_ok=True)
    if result is None:
        raise DomainError('XML não localizado no NF-Stock para esta chave.',404,'nfstock_not_found')
    return result


def by_nsu(crm, target, token, nsu):
    return fetch_json(f'{HOST}/api/v1/{crm}/{target}/documentos/{nsu}?Xml=true', token, missing_ok=True)


def matches(model, key, raw, event=False):
    root = _xml_tree(raw)
    if event:
        references = {'cte':('procEventoCTe','chCTe'), 'nfse':('evento','chNFSe')}
        if model not in references:
            return False
        tag, field = references[model]
        keys = {node.text for node in root.iterfind('.//{*}'+field)}
        return root.tag.rsplit('}',1)[-1]==tag and keys=={key}
    if model=='nfse':
        if root.tag!='{http://www.sped.fazenda.gov.br/nfse}NFSe':
            return municipal_xml(root)
        info=root.find('{*}infNFSe')
        return info is not None and info.get('Id')=='NFS'+key
    if model=='cte':
        info=root.find('{*}infCte') if root.tag.endswith('}CTe') else root.find('{*}CTe/{*}infCte')
        return info is not None and info.get('Id')=='CTe'+key and info.findtext('{*}ide/{*}mod')=='57'
    info=root.find('{*}infNFe') if root.tag.endswith('}NFe') else root.find('{*}NFe/{*}infNFe')
    return (info is not None and info.get('Id')=='NFe'+key
            and info.findtext('{*}ide/{*}mod')==('65' if model=='nfce' else '55'))


def public(job):
    names = ('id','target','mode','start','end','position','page','state','detail','processed','missing','ignored',
             'created','updated','retry_at')
    return {k:job[k] for k in names} | {'archive_count':job.get('archive_count',0),'model': MODELS[job['model']] if job['mode']=='dates' else None}


def markers(job):
    return 'nfstock-range-keys:'+job['id']


def clear_keys(conn, cid, job):
    conn.execute('DELETE FROM operations WHERE company_id=? AND scope=?', (cid, markers(job)))


class RangeJobs:
    def __init__(self, service):
        self.service = service
        self.db = service.db
        self.fetch_page, self.fetch_key, self.fetch_nsu = period_page, by_key, by_nsu
        # Signed links can expire. Persist references only and renew the page after a restart.
        self.page_links = OrderedDict()
        self.cache_lock = Lock()

    def list(self, conn, cid):
        return [public(json.loads(r[0])) for r in conn.execute(
            'SELECT result_json FROM operations WHERE company_id=? AND scope=? ORDER BY key', (cid,SCOPE))]

    def lock(self, conn, cid):
        # Match the global -> company lock order used by continuous collection
        # and credential changes; authorization and archive writes are one decision.
        self.service.lock_company(conn,cid)

    def save(self, conn, cid, job):
        remember(conn,cid,SCOPE,job['target'],job)
        key=f"{ACTIVE}{cid}:{job['target']}"
        if job['state'] in ('queued','running','waiting'):
            ready_at=max(job['lease_until'],job['retry_at'])
            conn.execute("""INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key)
                DO UPDATE SET value=excluded.value""",(key,str(ready_at)))
        else:
            conn.execute('DELETE FROM meta WHERE key=?',(key,))
            if job['state']=='completed':
                remember(conn,cid,ARCHIVES,job['id'],public(job))

    def start(self, cid, uid, target, payload):
        mode, start, end = interval(payload)
        with self.db.transaction() as conn:
            self.lock(conn,cid)
            config = self.service.access(conn,cid,uid,target,True,require_enabled=True)
            old = record(conn,cid,SCOPE,target)
            if old and old['state'] in ('queued','running','waiting','paused'):
                if (old['mode'],old['start'],old['end'],old['connection']) == (mode,start,end,config['connection']):
                    return public(old)
                raise DomainError('Conclua ou cancele a busca deste estabelecimento antes de iniciar outra.',409)
            job = dict(id=secrets.token_hex(16), target=target, uid=uid, connection=config['connection'],
                       crm=config['crm'], mode=mode, start=start, end=end, position=start, model=0, page=1,
                       pending=[], snapshot=None, listed=0, processed=0, missing=0, ignored=0, archive_count=0,
                       state='queued', detail='', retry_at=0, lease='', lease_until=0, created=now(), updated=now())
            self.save(conn,cid,job)
            audit(conn,cid,str(uid),'start','nfstock-range',job['id'],{'target':target,'mode':mode,'start':start,'end':end})
            return public(job)

    def change(self, cid, uid, target, job_id, action):
        with self.db.transaction() as conn:
            self.lock(conn,cid)
            config = self.service.access(conn,cid,uid,write=True)
            job = record(conn,cid,SCOPE,target)
            if job.get('id') != job_id:
                raise DomainError('Busca histórica não encontrada neste estabelecimento.',404)
            if action=='resume' and job['state']=='paused':
                config = self.service.access(conn,cid,uid,target,True,require_enabled=True)
                if (job['crm'],job['connection']) != (config['crm'],config['connection']):
                    raise DomainError('A conta NF-Stock mudou. Inicie uma nova busca.',409)
                if job.pop('restart_page',False):
                    clear_keys(conn,cid,job)
                    job.update(page=1,pending=[],linked=[],events=[],listed=0,snapshot=None,processed=job.get('before_window',0))
                    job.pop('event_for',None)
                    job.pop('page_signature',None)
                job.update(state='queued',uid=uid)
            elif action=='cancel' and job['state'] not in ('completed','cancelled'):
                from .permissions import require
                require(conn,uid,cid,'fiscal.imports','import')
                clear_keys(conn,cid,job)
                conn.execute('DELETE FROM operations WHERE company_id=? AND scope=?',(cid,MEMBERS+job_id))
                job.update(state='cancelled',pending=[],archive_count=0)
            else:
                raise DomainError('Ação incompatível com a situação da busca.',409)
            job.update(lease='',lease_until=0,detail='',updated=now())
            self.save(conn,cid,job)
            audit(conn,cid,str(uid),action,'nfstock-range',job_id,{'target':target})
            return public(job)

    def due(self, job):
        return job['state'] in ('queued','running','waiting') and max(job['retry_at'],job['lease_until']) <= self.service.clock()

    def authorize(self, conn, cid, job):
        config = self.service.access(conn,cid,job['uid'],job['target'],True,require_enabled=True)
        if (job['crm'],job['connection']) != (config['crm'],config['connection']):
            raise DomainError('A conta vinculada ao estabelecimento mudou.',409)
        return config

    def step(self, cid, target):
        lease = secrets.token_hex(12)
        with self.db.transaction() as conn:
            self.lock(conn,cid)
            job = record(conn,cid,SCOPE,target)
            if not job:
                conn.execute('DELETE FROM meta WHERE key=?',(f'{ACTIVE}{cid}:{target}',))
                return
            if not self.due(job):
                return
            job.update(state='running',lease=lease,lease_until=self.service.clock()+90)
            self.save(conn,cid,job)
        try:
            with self.db.read() as conn:
                config = self.authorize(conn,cid,job)
            response = self.fetch_step(config,target,job)
            with self.db.transaction() as conn:
                self.lock(conn,cid)
                if record(conn,cid,SCOPE,target).get('lease') != lease:
                    return
                current = self.authorize(conn,cid,job)
                if current['revision'] != config['revision']:
                    raise DomainError('Os parâmetros mudaram durante a busca. Retome para continuar.',409)
                self.advance(conn,cid,job,response)
                job.update(lease='',lease_until=0,detail='',retry_at=0,attempts=0,updated=now())
                self.save(conn,cid,job)
        except DomainError as exc:
            with self.db.transaction() as conn:
                self.lock(conn,cid)
                saved = record(conn,cid,SCOPE,target)
                if saved.get('lease') == lease:
                    attempts = saved.get('attempts',0)+1
                    limited = exc.status==429 or (exc.code in ('nfstock_remote','nfstock_timeout') and attempts<=6)
                    saved.update(state='waiting' if limited else 'paused',detail=exc.detail,
                                 attempts=attempts, retry_at=self.service.clock()+getattr(exc,'wait',min(600,5*2**min(attempts,7))) if limited else 0,
                                 restart_page=exc.code=='nfstock_range_pagination',
                                 lease='',lease_until=0,updated=now())
                    self.save(conn,cid,saved)

    @staticmethod
    def event_reference(item):
        event = item.get('evento_cancelamento') if isinstance(item,dict) else None
        return isinstance(event,dict) and bool(event.get('emissao') or event.get('url_download'))

    @classmethod
    def signature(cls, items):
        # A renewal may legitimately change signed URLs. Compare the ordered
        # document identities and fiscal metadata, not the expiring signatures.
        def entry(item):
            if not isinstance(item,dict):
                return None
            event = item.get('evento_cancelamento')
            return [item.get('chave'),item.get('emissao'),item.get('status'),
                    cls.event_reference(item),event.get('emissao') if isinstance(event,dict) else None]
        return digest([entry(item) for item in items])

    def page_references(self, job, items):
        refs = {}
        for item in items:
            if not isinstance(item,dict) or not isinstance(item.get('chave'),str):
                continue
            event = item.get('evento_cancelamento')
            refs[item['chave']] = (item.get('url_download'), event.get('url_download') if isinstance(event,dict) else None)
        with self.cache_lock:
            slot = (job['id'],job['position'],job['model'],job['page'])
            self.page_links[slot] = refs
            self.page_links.move_to_end(slot)
            if len(self.page_links)>128:
                self.page_links.popitem(last=False)
        return refs

    def listed_link(self, config, target, job, key, *, refresh=False):
        slot = (job['id'],job['position'],job['model'],job['page'])
        with self.cache_lock:
            refs = self.page_links.get(slot)
        if refs is None or refresh:
            page = self.service.remote(config,target,lookup=lambda crm,t,token:self.fetch_page(crm,t,token,job))
            total,pages,items = parse_page(page,job['page'])
            if ([total,pages]!=job['snapshot'] or self.signature(items)!=job.get('page_signature')
                    or not any(isinstance(i,dict) and i.get('chave')==key for i in items)):
                raise DomainError('A listagem do NF-Stock mudou. Retome a janela.',409,'nfstock_range_pagination')
            refs = self.page_references(job,items)
        return refs.get(key,(None,None))[1 if job.get('event_for') else 0]

    def fetch_step(self,config,target,job):
        if job['mode']=='nsu':
            result = self.service.remote(config,target,lookup=lambda crm,t,token:self.fetch_nsu(crm,t,token,job['position']))
            return self.service.hydrate(config,target,result)
        if not job['pending']:
            return self.service.remote(config,target,lookup=lambda crm,t,token:self.fetch_page(crm,t,token,job))
        key = job['pending'][0]
        event = bool(job.get('event_for'))
        # Revalidate the complete staged page after process restart even when
        # the original listing used a lookup by key rather than a signed URL.
        url = self.listed_link(config,target,job,key)
        if url or key in job.get('linked',[]) or event:
            for refresh in (False,True):
                if refresh:
                    url = self.listed_link(config,target,job,key,refresh=True)
                if url:
                    try:
                        return self.service.hydrate(config,target,{'chave':key,'modelo':MODELS[job['model']],
                                                                    'url_download':url})
                    except DomainError as exc:
                        if exc.code!='nfstock_link':
                            raise
            if event:
                raise DomainError('O NF-Stock não entregou o XML do evento de cancelamento.',502,'nfstock_missing_xml')
        result = self.service.remote(config,target,lookup=lambda crm,t,token:self.fetch_key(crm,t,token,key))
        return self.service.hydrate(config,target,result)

    def advance(self, conn, cid, job, response):
        if job['mode']=='dates' and not job['pending']:
            self.stage_page(conn,cid,job,response)
        else:
            exact = job['mode']=='nsu'
            if exact and response is None:
                job['missing'] += 1
            else:
                field, expected = ('nsu',int(job['position'])) if exact else ('chave',job['pending'][0])
                if not isinstance(response,dict) or response.get(field) != expected:
                    raise DomainError('Documento retornado diverge da referência solicitada.',502,'nfstock_contract')
                if exact:
                    nsu, raw = original(response,1)
                else:
                    nsu = response.get('nsu')
                    raw = xml_content({'modelo':MODELS[job['model']]} | response)
                if raw is NO_XML:
                    if not exact:
                        raise DomainError('O NF-Stock não retornou o XML do modelo solicitado.',502)
                    job['ignored'] += 1
                else:
                    if not exact and not matches(MODELS[job['model']],expected,raw,event=bool(job.get('event_for'))):
                        raise DomainError('O conteúdo do XML diverge da chave ou do modelo solicitado.',502)
                    batch=queue_original(conn,cid,'nfstock:'+job['connection'],job['target'],'documental',
                                         'NF-Stock',f'nfstock-{nsu or expected}.xml',raw)
                    job['archive_count']=job.get('archive_count',0)+remember_member(conn,cid,job,batch,response,nsu)
                    job['processed'] += 1
            if exact:
                if job['position']==job['end']:
                    job['state']='completed'
                else:
                    job['position']=str(int(job['position'])+1)
                return
            if expected in job.get('events',[]) and not job.get('event_for'):
                job['event_for'] = expected
                return
            job.pop('event_for',None)
            job['pending'].pop(0)
        if not job['pending']:
            self.next_page(conn,cid,job)

    def stage_page(self, conn, cid, job, response):
        total,pages,items = parse_page(response,job['page'])
        if job['snapshot'] not in (None,[total,pages]):
            raise DomainError('A listagem do NF-Stock mudou. Retome para reler esta janela.',409,'nfstock_range_pagination')
        job['snapshot']=[total,pages]
        end=window_end(job['position'],job['end'])
        for item in items:
            key=item.get('chave') if isinstance(item,dict) else None
            issued=item.get('emissao') if isinstance(item,dict) else None
            if not isinstance(key,str) or not re.fullmatch('[0-9A-Za-z_-]{1,128}',key):
                raise DomainError('A lista histórica contém uma chave inválida.',502,'nfstock_contract')
            if not isinstance(issued,str) or not job['position'] <= issued[:10] <= end:
                raise DomainError('A lista contém documento fora do período de emissão consultado.',502,'nfstock_contract')
            added=conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
                VALUES(?,?,?,'','{}',?) ON CONFLICT DO NOTHING""",(cid,markers(job),key,now()))
            if added.rowcount!=1:
                raise DomainError('Chave repetida na paginação. Retome para reler esta janela.',409,'nfstock_range_pagination')
            job['pending'].append(key)
        refs = self.page_references(job,items)
        job['linked'] = [key for key,(url,_) in refs.items() if url]
        job['events'] = [item['chave'] for item in items if self.event_reference(item)]
        job['page_signature'] = self.signature(items)
        job['listed']+=len(items)

    def next_page(self, conn, cid, job):
        total,pages=job['snapshot']
        job.pop('page_signature',None)
        if job['page']<pages:
            job['page']+=1
            return
        if total!=job['listed']:
            raise DomainError('Listagem histórica incompleta. Retome para reler esta janela.',409,'nfstock_range_pagination')
        clear_keys(conn,cid,job)
        last=window_end(job['position'],job['end'])
        job.update(page=1,snapshot=None,listed=0,before_window=job['processed'])
        if job['model']<len(MODELS)-1:
            job['model']+=1
        elif last==job['end']:
            job['state']='completed'
        else:
            job.update(model=0,position=(date.fromisoformat(last)+timedelta(days=1)).isoformat())

    async def run(self):
        def ready():
            with self.db.read() as conn:
                # Locale ordering can put a key ending in ":1" after ";". Match the actual prefix.
                rows=conn.execute('SELECT key,value FROM meta WHERE key LIKE ? ORDER BY key',(ACTIVE+'%',))
                tasks=[]
                for key,when in ((r[0],r[1]) for r in rows):
                    if float(when)<=self.service.clock():
                        cid,target=key[len(ACTIVE):].split(':',1)
                        tasks.append((int(cid),target))
                return tasks
        while True:
            try:
                jobs=await asyncio.to_thread(ready)
                for cid,target in jobs:
                    await asyncio.to_thread(self.step,cid,target)
                if jobs:
                    continue
            except Exception as exc:
                LOG.warning('Busca histórica NF-Stock interrompida: %s',type(exc).__name__)
            await asyncio.sleep(3)
