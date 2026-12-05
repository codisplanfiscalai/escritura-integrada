"""Stream the exact originals acquired by one completed search, including ZIP64 archives."""
import io
import json
import re
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Query, Request
from fastapi.responses import Response, StreamingResponse

from .core import DomainError, digest, now, pack
from .permissions import require

ARCHIVES = 'nfstock-range-archives-v1'
MEMBERS = 'nfstock-range-xml:'
JOIN = """FROM operations o LEFT JOIN intake_batches b
    ON b.protocol=o.key AND b.sha=o.request_hash AND b.company_id=o.company_id
    AND b.origin='NF-Stock' AND b.establishment=?
    WHERE o.company_id=? AND o.scope=?"""


def remember_member(conn, cid, job, queued, document, nsu):
    key = document.get('chave')
    name = key if isinstance(key,str) and re.fullmatch('[0-9A-Za-z_-]{1,128}',key) else f'NSU-{nsu}'
    filename = f"{name}-{queued['sha256'][:16]}.xml"
    result = conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
        (cid,MEMBERS+job['id'],queued['protocol'],queued['sha256'],pack(filename),now()))
    return result.rowcount


class ZipBlocks(io.RawIOBase):
    def __init__(self):
        super().__init__()
        self.block = bytearray()
        self.position = 0

    def write(self, data):
        self.block.extend(data)
        self.position += len(data)
        return len(data)

    def tell(self):
        return self.position

    def take(self):
        data = bytes(self.block)
        self.block.clear()
        return data


def stream_originals(db, params, expected):
    sink = ZipBlocks()
    after = ''
    count = 0
    with ZipFile(sink, 'w', ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        while True:
            with db.read(snapshot=True) as conn:
                members = conn.execute('SELECT o.key,o.result_json,o.request_hash,b.protocol '+JOIN+
                    ' AND o.key>? ORDER BY o.key LIMIT 64', (*params,after)).fetchall()
                if not members:
                    break
                for member in members:
                    original = conn.execute('SELECT raw FROM intake_batches WHERE company_id=? AND protocol=?',
                                            (params[1],member['protocol'])).fetchone()
                    if not original or digest(bytes(original[0]))!=member['request_hash']:
                        raise DomainError('Um XML do período está indisponível ou diverge do original arquivado.',409)
                    archive.writestr(json.loads(member['result_json']),bytes(original[0]))
                    after = member['key']
                    count += 1
                    if len(sink.block)>=1024*1024:
                        break
            # Release the read transaction before sending data to a slow client.
            yield sink.take()
        if count!=expected:
            raise DomainError('A lista de originais está incompleta.',409)
    yield sink.take()


def register(app, service, base):
    from .nfstock import record

    @app.get(base+'/originals')
    def originals(cid:int, request:Request, offset:int=Query(0,ge=0), q:str=Query('',max_length=64)):
        with service.db.read(snapshot=True) as conn:
            uid = request.state.session['user']['id']
            service.access(conn,cid,uid)
            require(conn,uid,cid,'fiscal.imports','read')
            term = '%'+q.strip()+'%'
            rows = conn.execute("""SELECT b.protocol,b.filename,b.establishment,b.created,b.state,
                f.layout,f.competence,f.doc FROM intake_batches b
                LEFT JOIN intake_files f ON f.protocol=b.protocol AND f.position=1
                WHERE b.company_id=? AND b.origin='NF-Stock'
                AND (?='' OR b.filename LIKE ? OR b.establishment LIKE ? OR f.doc LIKE ? OR f.competence LIKE ?)
                ORDER BY b.created DESC,b.protocol DESC LIMIT 31 OFFSET ?""",
                (cid,q.strip(),term,term,term,term,offset)).fetchall()
            return {'rows':[dict(row) for row in rows[:30]],'more':len(rows)>30}

    @app.get(base+'/originals/{protocol}.xml')
    def original_file(cid:int,protocol:str,request:Request):
        with service.db.read(snapshot=True) as conn:
            uid = request.state.session['user']['id']
            service.access(conn,cid,uid)
            require(conn,uid,cid,'fiscal.imports','export')
            row = conn.execute("""SELECT raw,sha,filename FROM intake_batches WHERE company_id=?
                AND origin='NF-Stock' AND protocol=?""",(cid,protocol)).fetchone()
            if not row:
                raise DomainError('XML não encontrado no acervo desta empresa.',404)
            raw = bytes(row['raw'])
            if digest(raw)!=row['sha']:
                raise DomainError('O conteúdo armazenado diverge do XML recebido.',409)
            filename = re.sub(r'[^A-Za-z0-9_.-]','_',row['filename'])
        return Response(raw,media_type='application/xml',headers={
            'Content-Disposition':f'attachment; filename="{filename}"','Cache-Control':'no-store'})

    @app.get(base+'/ranges/archives')
    def archives(cid:int, request:Request, offset:int=Query(0,ge=0)):
        with service.db.read(snapshot=True) as conn:
            service.access(conn,cid,request.state.session['user']['id'])
            rows = conn.execute("""SELECT result_json FROM operations WHERE company_id=? AND scope=?
                ORDER BY created_at DESC,key DESC LIMIT 21 OFFSET ?""",(cid,ARCHIVES,offset)).fetchall()
            return {'rows':[json.loads(r[0]) for r in rows[:20]],'more':len(rows)>20}

    @app.get(base+'/ranges/{job_id}/originals.zip')
    def download(cid:int, job_id:str, request:Request):
        uid=request.state.session['user']['id']
        with service.db.read(snapshot=True) as conn:
            service.access(conn,cid,uid)
            require(conn,uid,cid,'fiscal.imports','export')
            entry=record(conn,cid,ARCHIVES,job_id)
            if not entry:
                raise DomainError('Sincronização concluída não encontrada para esta empresa.',404)
            expected=entry.get('archive_count',0)
            if not expected:
                raise DomainError('Esta sincronização não retornou XMLs.',409)
            params=(entry['target'],cid,MEMBERS+job_id)
            counts=conn.execute('SELECT count(o.key) AS members,count(b.protocol) AS originals '+JOIN,params).fetchone()
            if counts['members']!=expected or counts['originals']!=expected:
                raise DomainError('Confira o acervo. Há um original indisponível para este ZIP.',409)
        filename=f"nfstock-{entry['target']}-{entry['start']}-{entry['end']}.zip"
        return StreamingResponse(stream_originals(service.db,params,expected),media_type='application/zip',
            headers={'Content-Disposition':f'attachment; filename="{filename}"','Cache-Control':'no-store'})
