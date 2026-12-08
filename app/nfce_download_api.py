"""Web access to batch snapshots, installation health and byte-for-byte originals."""
import json
from fastapi import Body, Query, Request, Response
from fastapi.responses import FileResponse

from . import nfce_download_exports as exports, nfce_download_policy as policy
from .core import DomainError, audit, now
from .nfce_downloads import RESULTS, action, batch_row, batch_summary, create, once, task_summary


def register(app, db, path, check_period):
    base=path+"/svrs-batches"

    def active_company(cid, request):
        if request.state.session["active_company_id"] != cid:
            raise DomainError("Ative a empresa do lote antes de consultar a coleta.", 409, "stale_context")

    def scoped(conn,cid,bid,request):
        active_company(cid, request)
        b=batch_row(conn,cid,bid)
        check_period(request,b["period"])
        return b

    @app.get(path+"/svrs-monitors")
    def monitors(cid:int,request:Request):
        active_company(cid, request)
        with db.read() as conn:
            rows=conn.execute("""SELECT s.credential,s.tax_id FROM sync_installations s JOIN integration_credentials c
                ON c.id=s.credential WHERE c.company_id=? AND c.revoked=0 ORDER BY s.name""",(cid,))
            result=[]
            for r in rows:
                try: data=policy.installation(conn,cid,r["tax_id"],r["credential"])
                except DomainError: continue
                result.append({k:data[k] for k in ("id","name","establishment","enabled","compatible","reason","seen","validation_blocked")})
            return {"items":result}

    @app.post(base,status_code=201)
    def add(cid:int,request:Request,response:Response,body:dict=Body(...)):
        policy.validate("BatchCreate", body)
        check_period(request,body["period"])
        with db.transaction() as conn:
            result,fresh=create(conn,cid,request.state.session["user"]["id"],body,request.headers.get("Idempotency-Key"))
        if not fresh: response.status_code=200
        return result

    @app.get(base)
    def listing(cid:int,request:Request,period:str,establishment:str="",cursor:str="",limit:int=Query(50,ge=1,le=100)):
        active_company(cid, request)
        pa=check_period(request,period)
        with db.read(snapshot=True) as conn:
            sql="SELECT * FROM nfce_download_batches WHERE company_id=? AND period=?"
            args=[cid,pa]
            if establishment: sql+=" AND establishment=?"; args.append(establishment)
            if cursor:
                prior=batch_row(conn,cid,cursor)
                if prior["period"]!=pa: raise DomainError("Cursor inválido.",422)
                sql+=" AND (created_at<? OR (created_at=? AND id<?))"; args.extend([prior["created_at"],prior["created_at"],cursor])
            rows=list(conn.execute(sql+" ORDER BY created_at DESC,id DESC LIMIT ?",[*args,limit+1]))
            return dict(items=[batch_summary(conn,b) for b in rows[:limit]],next_cursor=rows[limit-1]["id"] if len(rows)>limit else None)

    @app.get(base+"/{bid}")
    def detail(cid:int,bid:str,request:Request):
        with db.read(snapshot=True) as conn: return batch_summary(conn,scoped(conn,cid,bid,request))

    @app.get(base+"/{bid}/items")
    def items(cid:int,bid:str,request:Request,cursor:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),result:str=""):
        if result and result not in RESULTS: raise DomainError("Filtro de resultado inválido.",422)
        with db.read(snapshot=True) as conn:
            b=scoped(conn,cid,bid,request)
            sql="""SELECT t.*,i.result,i.position,i.effective_installation_id,i.sha AS item_sha,i.protocol AS item_protocol,
                i.completed_at FROM nfce_download_batch_items i JOIN nfce_download_tasks t ON t.id=i.task_id
                WHERE i.company_id=? AND i.batch_id=? AND i.position>?"""
            args=[cid,bid,cursor]
            if result: sql+=" AND i.result=?"; args.append(result)
            rows=list(conn.execute(sql+" ORDER BY i.position LIMIT ?",[*args,limit+1]))
            return dict(items=[dict(task=task_summary(r),result=r["result"],requested_installation_id=b["requested_installation_id"],
                effective_installation_id=r["effective_installation_id"],result_sha256=r["item_sha"],result_protocol=r["item_protocol"],
                completed_at=r["completed_at"]) for r in rows[:limit]],next_cursor=str(rows[limit-1]["position"]) if len(rows)>limit else None)

    @app.get(base+"/{bid}/items/{tid}/original")
    def original(cid:int,bid:str,tid:str,request:Request):
        with db.read(snapshot=True) as conn:
            b = scoped(conn, cid, bid, request)
            row = conn.execute("""SELECT t.access_key,i.archive_id,i.sha FROM nfce_download_batch_items i
                JOIN nfce_download_tasks t ON t.id=i.task_id WHERE i.company_id=? AND i.batch_id=? AND i.task_id=?
                AND i.result IN ('available','already_available')""", (cid, bid, tid)).fetchone()
            if not row: raise DomainError("Este item ainda não tem original confirmado.", 404)
            key = row["access_key"]
            raw = exports.original_bytes(conn, b, key, row["archive_id"], row["sha"])
        return Response(raw, media_type="application/xml", headers={"Content-Disposition":f'attachment; filename="{key}.xml"',
                                                                    "Cache-Control":"no-store"})

    @app.post(base+"/{bid}/actions")
    def change(cid:int,bid:str,request:Request,body:dict=Body(...)):
        with db.transaction() as conn:
            scoped(conn,cid,bid,request)
            return once(conn, cid, "nfce-svrs-action", request.headers.get("Idempotency-Key"), bid, body,
                        lambda: action(conn, cid, request.state.session["user"]["id"], bid, body))

    @app.get(base+"/{bid}/manifest")
    def manifest(cid:int,bid:str,request:Request,format:str="json"):
        with db.read(snapshot=True) as conn:
            b=scoped(conn,cid,bid,request)
            data=exports.public_manifest(b,exports.entries(conn,b),now())
        if format=="json": return data
        if format!="csv": raise DomainError("Formato inválido.",422)
        return Response(exports.as_csv(data),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=manifesto.csv","Cache-Control":"no-store"})

    @app.post(base+"/{bid}/exports",status_code=202)
    def prepare(cid:int,bid:str,request:Request,body:dict=Body(...)):
        policy.validate("ExportCreate",body)
        with db.transaction() as conn:
            b=scoped(conn,cid,bid,request)
            def make():
                info = exports.prepare(conn, b, body)
                audit(conn, cid, str(request.state.session["user"]["id"]), "export", "nfce-svrs", bid, {"export_id":info["id"]})
                return info
            return once(conn, cid, "nfce-svrs-export", request.headers.get("Idempotency-Key"), bid, body, make)

    @app.get(base+"/{bid}/exports/{eid}")
    def status(cid:int,bid:str,eid:str,request:Request):
        with db.read() as conn:
            scoped(conn,cid,bid,request)
            return exports.status(conn,cid,bid,eid)

    @app.get(base+"/{bid}/exports/{eid}/parts/{part}")
    def download(cid:int,bid:str,eid:str,part:int,request:Request):
        with db.read() as conn:
            scoped(conn,cid,bid,request)
            row=exports.record(conn,cid,bid,eid)
            info=json.loads(row["parts"])
        if info["state"]!="ready" or not 1<=part<=len(info["parts"]):
            raise DomainError("Parte da exportação indisponível.",404)
        file=exports.directory(db)/eid/info["ticket"]/f"{part}.zip"
        if not file.is_file(): raise DomainError("Parte da exportação indisponível.",410)
        return FileResponse(file,media_type="application/zip",filename=info["parts"][part-1]["filename"],headers={"Cache-Control":"no-store"})
