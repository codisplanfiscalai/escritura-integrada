from datetime import datetime, timezone, timedelta
import json
from .assisted_store import environment
from .core import DomainError, now, period

# Latest version per operation; simultaneous, contradictory evidence is explicit.
POSITIONS = """
 WITH ranked AS (
 SELECT r.*,f.origin,f.hash,f.ticket,f.acquired,
 DENSE_RANK() OVER (PARTITION BY r.role,r.identity ORDER BY r.changed DESC) AS ranking
 FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 WHERE f.company_id=? AND f.env=? AND r.period=? AND
 (f.kind='xml' OR f.origin IN ('API RFB','API CGIBS') OR ?='all')
 ), current AS (
 SELECT doc,role,identity,min(data) data,COUNT(DISTINCT fingerprint)>1 conflict,
 max(acquired) acquired, group_concat(DISTINCT origin) origin
 FROM ranked WHERE ranking=1 GROUP BY doc,role,identity
 ), cancels AS (
 SELECT DISTINCT r.doc FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 WHERE f.company_id=? AND f.env=? AND r.role='cancelamento'
 ), positions AS (
 SELECT current.doc,
 max(CASE WHEN role IN ('emitido','recebido') THEN role END) direction,
 max(CASE WHEN role IN ('emitido','recebido') THEN json_extract(data,'$.number') END) number,
 max(CASE WHEN role IN ('emitido','recebido') THEN json_extract(data,'$.cbs') END) xml_cbs,
 max(CASE WHEN role IN ('emitido','recebido') THEN json_extract(data,'$.ibs') END) xml_ibs,
 sum(CASE WHEN role='debito' THEN json_extract(data,'$."cbs.apurado"') END) debit,
 sum(CASE WHEN role='debito' THEN json_extract(data,'$."cbs.saldoDevedor"') END) due,
 sum(CASE WHEN role='credito' THEN json_extract(data,'$."cbs.apurado"') END) credit,
 sum(CASE WHEN role='credito' THEN json_extract(data,'$."cbs.apropriacao.apropriado"') END) appropriated,
 sum(CASE WHEN role='ibs' THEN json_extract(data,'$.DEBITO_EM_ABERTO') END) ibs_change,
 sum(CASE WHEN role='pagamento' THEN json_extract(data,'$.principal') END) payments,
 sum(CASE WHEN role='recolhimento' THEN json_extract(data,'$.principal') END) collections,
 max(role='ibs') has_ibs,(max(conflict) OR count(DISTINCT CASE WHEN role IN ('emitido','recebido') THEN role END)>1) conflict,
 max(cancels.doc IS NOT NULL) cancelled,
 max(acquired) acquired,group_concat(DISTINCT origin) origin
 FROM current LEFT JOIN cancels ON current.doc=cancels.doc GROUP BY current.doc
 ), compared AS (
 SELECT *,CASE WHEN conflict THEN 'Conflito de versões' WHEN cancelled THEN 'Cancelamento recebido'
 WHEN direction IS NULL THEN 'Somente no extrato' WHEN debit IS NULL AND credit IS NULL THEN 'Aguardando CBS'
 WHEN xml_cbs IS NULL THEN 'Sem destaque comparável'
 WHEN (direction='emitido' AND debit IS NOT NULL AND credit IS NULL) OR
      (direction='recebido' AND credit IS NOT NULL AND debit IS NULL) THEN
 CASE WHEN xml_cbs=coalesce(debit,credit) THEN 'Valores coincidentes' ELSE 'Diferença de valor' END
 ELSE 'Conferir natureza' END AS status FROM positions)
"""


def panel(conn, cid, env, pa, page=1, query="", status="", source="api"):
    if source not in ("api", "all"):
        raise DomainError("Fonte de posição inválida.")
    params = (cid, environment(env), period(pa), source, cid, env)
    if page < 1 or page > 1000000 or len(query) > 120 or len(status) > 40:
        raise DomainError("Filtro inválido.")
    from .sql_support import dialect
    from pathlib import Path
    positions = POSITIONS if getattr(conn,"backend","sqlite") != "postgresql" else (Path(__file__).parent/"data/postgres/assisted_positions.sql").read_text()
    totals = dict(
        conn.execute(
            positions
            + """
      SELECT COUNT(*) documents,
      SUM(CASE WHEN NOT conflict THEN payments END) payments,
      SUM(CASE WHEN NOT conflict THEN collections END) collections,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND direction='emitido' THEN xml_cbs END) xml_issued,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND direction='recebido' THEN xml_cbs END) xml_received,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND direction='emitido' THEN xml_ibs END) ibs_issued,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND direction='recebido' THEN xml_ibs END) ibs_received,
      SUM(CASE WHEN NOT conflict THEN due END) due,
      SUM(CASE WHEN NOT conflict THEN appropriated END) appropriated,
      SUM(CASE WHEN NOT conflict THEN ibs_change END) ibs_change,
      COUNT(CASE WHEN status='Diferença de valor' THEN 1 END) differences FROM compared""",
            params,
        ).fetchone()
    )
    where = " FROM compared WHERE (instr(doc,?)>0 OR instr(coalesce(number,''),?)>0) AND (?='' OR status=?)"
    where = dialect(conn,where,where.replace("instr(","strpos("))
    args = params + (query, query, status, status)
    count = conn.execute(positions + "SELECT count(*)" + where, args).fetchone()[0]
    rows = [
        dict(r)
        for r in conn.execute(
            positions
            + "SELECT *"
            + where
            + " ORDER BY acquired DESC,doc LIMIT 50 OFFSET ?",
            args + ((page - 1) * 50,),
        )
    ]
    # Escrituração pode ocorrer em mês diverso da emissão. Exibir o período efetivo.
    if rows:
        keys = [r["doc"] for r in rows]
        marks = ",".join("?" for _ in keys)
        booked = {}
        for d in conn.execute(
            f"SELECT id,key,period,status,extra_json FROM documents WHERE company_id=? AND key IN ({marks}) ORDER BY id",
            (cid, *keys),
        ):
            status_book = (
                "cancelado"
                if json.loads(d["extra_json"]).get("book_cancellation")
                else d["status"]
            )
            booked.setdefault(d["key"], []).append(
                dict(id=d["id"], period=d["period"], status=status_book)
            )
        calculated = {}
        for e in conn.execute(f"""SELECT DISTINCT r.doc,e.sha,e.result FROM rtc_rows r
            JOIN rtc_files f ON f.id=r.file_id JOIN intake_evaluations e
            ON e.company_id=f.company_id AND e.env=f.env AND e.sha=f.hash
            WHERE f.company_id=? AND f.env=? AND r.doc IN ({marks})""",(cid,env,*keys)):
            calculated.setdefault(e["doc"],[]).append(json.loads(e["result"]))
        for r in rows:
            versions=calculated.get(r["doc"],[])
            for tax in ("CBS","IBS"):
                items=[x["amount"] for x in versions[0] if x["tax"]==tax] if len(versions)==1 else []
                r["estimated_"+tax.lower()]=sum(items) if items and None not in items and not r["cancelled"] and not r["conflict"] else None
            r["books"] = booked.get(r["doc"], []) if env == "beta-producao" else []
    jobs = [
        dict(r)
        for r in conn.execute(
            """SELECT id,kind,state,ticket,created,detail FROM rtc_requests
                  WHERE company_id=? AND env=? ORDER BY id DESC LIMIT 12""",
            (cid, env),
        )
    ]
    last = conn.execute(
        """SELECT max(acquired) FROM rtc_files WHERE company_id=? AND env=? AND origin='API RFB'
                         AND kind IN ('debito','credito')""",
        (cid, env),
    ).fetchone()[0]
    incomplete = [
        dict(r)
        for r in conn.execute(
            """SELECT request_id,count(*) total,sum(CASE WHEN state='recebida' THEN 1 ELSE 0 END) received,
              max(detail) detail FROM rtc_ibs_parts WHERE company_id=? AND env=? GROUP BY request_id
              HAVING sum(CASE WHEN state='recebida' THEN 1 ELSE 0 END)<count(*) ORDER BY max(created) DESC""",
            (cid, env),
        )
    ]
    if incomplete:
        totals["ibs_change"] = None
    services = []
    for kind in ("debito", "credito", "pagamento", "recolhimento"):
        recent = conn.execute(
            """SELECT acquired,ticket FROM rtc_files WHERE company_id=? AND env=? AND kind=? AND origin='API RFB'
                              ORDER BY acquired DESC,id DESC LIMIT 2""",
            (cid, env, kind),
        ).fetchall()
        coverage = "Sem retorno"
        if recent:
            last_seen = datetime.fromisoformat(recent[0]["acquired"])
            if last_seen < datetime.now(timezone.utc) - timedelta(days=8):
                coverage = "Mais de 8 dias sem coleta"
            elif len(recent) == 1:
                coverage = "Primeiro retorno disponível"
            elif last_seen - datetime.fromisoformat(recent[1]["acquired"]) > timedelta(
                days=8
            ):
                coverage = "Possível lacuna entre coletas"
            else:
                coverage = "Retornos incrementais"
        services.append(
            dict(
                kind=kind,
                last=recent[0]["acquired"] if recent else None,
                coverage=coverage,
            )
        )
    return dict(
        services=services,
        ibs_pending=incomplete,
        rows=rows,
        totals=totals,
        count=count,
        jobs=jobs,
        last=last,
        read_at=now(),
    )


def history(conn, cid, env, doc):
    if len(doc) > 160:
        raise DomainError("Chave inválida.")
    return [
        dict(r) | {"data": json.loads(r["data"])}
        for r in conn.execute(
            """SELECT f.id,f.kind,f.ticket,f.hash,
      f.origin,f.acquired,r.changed,r.role,r.period,r.data FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
      WHERE f.company_id=? AND f.env=? AND r.doc=? ORDER BY f.id DESC,r.changed DESC""",
            (cid, environment(env), doc),
        )
    ]
