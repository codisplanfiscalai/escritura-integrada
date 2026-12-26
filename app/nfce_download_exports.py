"""Immutable, company-scoped manifests and privately spooled ZIP parts."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import time
from zipfile import ZIP_DEFLATED, ZipFile

from .assisted_store import BETA
from .core import DomainError, digest, now, pack
from .nfce_downloads import stamp, strict_xml
from .sql_support import dialect

MAX_FILES, MAX_PART = 1000, 256*1024*1024


def entries(conn,b):
    rows=conn.execute("""SELECT t.access_key,i.result,i.sha,i.protocol,i.completed_at,i.reason,i.archive_id,
        t.state,t.error,f.acquired,b.channel FROM nfce_download_batch_items i JOIN nfce_download_tasks t ON i.task_id=t.id
        LEFT JOIN rtc_files f ON f.id=i.archive_id AND f.company_id=i.company_id
        LEFT JOIN intake_batches b ON b.protocol=i.protocol AND b.company_id=i.company_id
        WHERE i.company_id=? AND i.batch_id=? ORDER BY i.position""",(b["company_id"],b["id"]))
    return [dict(access_key=r["access_key"],result=r["result"],sha256=r["sha"],protocol=r["protocol"],acquired_at=r["acquired"],
        operational_channel=r["channel"] or ("acervo" if r["archive_id"] else "nfce_ba_svrs"),
        reason=r["reason"] or (json.loads(r["error"])["detail"] if r["result"]=="pending" and r["error"] else
                               "Acervo ainda indisponível." if r["result"]=="pending" else None),
        signature_verified=False,schema_validated=False,_file=r["archive_id"]) for r in rows]


def public_manifest(b,rows,created):
    return dict(batch_id=b["id"],company_id=b["company_id"],establishment=b["establishment"],period=b["period"],
        generated_at=created,entries=[{k:v for k,v in row.items() if k!="_file"} for row in rows])


def as_csv(manifest):
    out=io.StringIO(newline="")
    fields=("access_key","result","sha256","protocol","acquired_at","operational_channel","reason","signature_verified","schema_validated")
    writer=csv.DictWriter(out,fields)
    writer.writeheader()
    for row in manifest["entries"]:
        writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in row.items()})
    return out.getvalue()


def prepare(conn,b,body):
    if b["version"]!=body["batch_version"]: raise DomainError("O lote mudou. Atualize o resumo.",409)
    eid=secrets.token_hex(16)
    created=now()
    rows=entries(conn,b)
    payload=dict(batch={k:b[k] for k in ("id","company_id","establishment","period")},rows=rows)
    conn.execute("""INSERT INTO nfce_download_exports(id,company_id,establishment,batch_id,manifest,parts,created_at,expires)
        VALUES(?,?,?,?,?,?,?,?)""",(eid,b["company_id"],b["establishment"],b["id"],pack(payload),pack({"state":"pending"}),created,int(time.time())+86400))
    return status(conn,b["company_id"],b["id"],eid)


def record(conn,cid,bid,eid):
    r=conn.execute("SELECT * FROM nfce_download_exports WHERE company_id=? AND batch_id=? AND id=?",(cid,bid,eid)).fetchone()
    if not r: raise DomainError("Exportação indisponível.",404)
    if r["expires"]<=time.time(): raise DomainError("A exportação expirou.",410)
    return r


def status(conn,cid,bid,eid):
    r=record(conn,cid,bid,eid)
    data=json.loads(r["parts"])
    rows=json.loads(r["manifest"])["rows"]
    copies=sum(row["_file"] is not None for row in rows)
    return dict(id=r["id"],batch_id=bid,state=data["state"],included_count=copies,omitted_count=len(rows)-copies,
        parts=data.get("parts",[]),created_at=r["created_at"],expires_at=stamp(r["expires"]),detail=data.get("detail",""))


def directory(db):
    return Path(db.data_dir)/"nfce-exports"


def original_bytes(conn, b, key, file_id, expected_sha):
    row = conn.execute("SELECT raw,hash FROM rtc_files WHERE company_id=? AND env=? AND kind='xml' AND id=?",
                       (b["company_id"], BETA, file_id)).fetchone()
    if row:
        raw = bytes(row["raw"])
        if (key[6:20] == b["establishment"] and row["hash"] == expected_sha == digest(raw)
                and strict_xml(raw, key, b["period"])):
            return raw
    raise DomainError("O original deste item não está disponível com o hash confirmado.", 409)


def build_one(db):
    clock=int(time.time())
    with db.transaction() as conn:
        state=dialect(conn,"json_extract(parts,'$.state')","parts::jsonb ->> 'state'")
        until=dialect(conn,"CAST(json_extract(parts,'$.until') AS BIGINT)","CAST(parts::jsonb ->> 'until' AS BIGINT)")
        r=conn.execute(f"""SELECT * FROM nfce_download_exports WHERE expires>? AND ({state}='pending'
            OR ({state}='building' AND {until}<=?)) ORDER BY created_at,id LIMIT 1""",(clock,clock)).fetchone()
        if not r: return False
        ticket=secrets.token_hex(16)
        meta={"state":"building","ticket":ticket,"until":clock+180}
        conn.execute("UPDATE nfce_download_exports SET parts=? WHERE id=?",(pack(meta),r["id"]))
    parent=directory(db)/r["id"]
    path=parent/ticket
    parts=[]
    try:
        path.mkdir(mode=0o700,parents=True)
        data=json.loads(r["manifest"]); b,rows=data["batch"],data["rows"]
        manifest=pack(public_manifest(b,rows,r["created_at"])).encode()
        stream=None
        last_renew=clock
        try:
            for entry in [x for x in rows if x["_file"] is not None]:
                with db.read() as conn:
                    raw = original_bytes(conn, b, entry["access_key"], entry["_file"], entry["sha256"])
                if stream is None or count>=MAX_FILES or size+len(raw)>MAX_PART:
                    if stream: stream.close()
                    n=len(parts)+1; size=len(manifest); count=0
                    stream=ZipFile(path/f"{n}.zip","w",ZIP_DEFLATED,allowZip64=True)
                    stream.writestr("manifesto.json",manifest)
                    parts.append(dict(part=n,filename=f"nfce-ba-{b['period']}-{n}.zip",file_count=0,uncompressed_bytes=size))
                stream.writestr(entry["access_key"]+".xml",raw)
                count+=1; size+=len(raw)
                parts[-1].update(file_count=count,uncompressed_bytes=size)
                if time.time()-last_renew>30:
                    with db.transaction() as conn:
                        previous=pack(meta); last_renew=int(time.time()); meta["until"]=last_renew+180
                        if conn.execute("UPDATE nfce_download_exports SET parts=? WHERE id=? AND parts=?",(pack(meta),r["id"],previous)).rowcount!=1:
                            raise ValueError()
            if not parts:
                with ZipFile(path/"1.zip","w",ZIP_DEFLATED) as empty: empty.writestr("manifesto.json",manifest)
                parts.append(dict(part=1,filename=f"nfce-ba-{b['period']}-1.zip",file_count=0,uncompressed_bytes=len(manifest)))
        finally:
            if stream: stream.close()
        for part in parts:
            file=path/f"{part['part']}.zip"
            with file.open("rb") as src: part.update(sha256=hashlib.file_digest(src,"sha256").hexdigest(),zip_bytes=file.stat().st_size)
        result=dict(state="ready",ticket=ticket,parts=parts)
    except (OSError,ValueError,DomainError):
        shutil.rmtree(path,ignore_errors=True)
        result=dict(state="failed",detail="O original ou o armazenamento da exportação está indisponível.")
    with db.transaction() as conn:
        saved=conn.execute("UPDATE nfce_download_exports SET parts=? WHERE id=? AND parts=?",(pack(result),r["id"],pack(meta))).rowcount
    if not saved: shutil.rmtree(path,ignore_errors=True)
    return True


def cleanup(db):
    clock = int(time.time())
    expired = pack({"state":"expired"})
    with db.read() as conn:
        old = list(conn.execute("""SELECT id FROM nfce_download_exports WHERE expires<=? AND parts<>?
            ORDER BY expires LIMIT 25""", (clock, expired)))
        state = dialect(conn, "json_extract(parts,'$.state')", "parts::jsonb ->> 'state'")
        work = conn.execute(f"""SELECT 1 FROM nfce_download_exports WHERE expires>?
            AND {state} IN ('pending','building') LIMIT 1""", (clock,)).fetchone()
    for row in old:
        path = directory(db)/row["id"]
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass
        with db.transaction() as conn:
            conn.execute("UPDATE nfce_download_exports SET parts=?,manifest='{}' WHERE id=? AND expires<=?",
                         (expired, row["id"], clock))
    if work:
        build_one(db)
