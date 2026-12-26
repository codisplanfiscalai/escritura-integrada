from datetime import datetime, timezone, timedelta
import json
from .assisted_store import environment
from .assisted_originals import XML_ORDER
from .sql_support import dialect
from .core import DomainError, now, period

# Latest version per operation; simultaneous, contradictory evidence is explicit.
POSITIONS = """
 WITH scope(cid,env,pa) AS (VALUES (?,?,?)), relevant AS (
 SELECT DISTINCT r.doc FROM rtc_rows r JOIN rtc_files f ON f.id=r.file_id CROSS JOIN scope
 WHERE r.period=scope.pa AND f.company_id=scope.cid AND f.env=scope.env
 ), evidence AS (
 SELECT r.*,f.origin,f.hash,f.ticket,f.acquired,f.kind,
 CASE WHEN f.kind='xml' AND f.origin='recepção' AND EXISTS (
    SELECT 1 FROM operations o WHERE o.company_id=f.company_id AND o.key=f.ticket
    AND o.scope='fiscal-reception-run-v1' AND {provider}='nfe_distribution'
 ) THEN 'dfe' WHEN f.kind='xml' AND (f.origin='ADN' OR (f.origin='recepção' AND length(r.doc)=50))
 THEN 'adn' WHEN f.kind='xml' AND EXISTS (
    SELECT 1 FROM intake_batches b WHERE b.protocol=f.ticket AND b.company_id=f.company_id
 ) THEN 'client' ELSE 'other' END AS channel
 FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 JOIN relevant ON relevant.doc=r.doc CROSS JOIN scope
 WHERE f.company_id=scope.cid AND f.env=scope.env
 AND (r.period=scope.pa OR (f.kind='xml' AND r.role IN ('emitido','recebido'))) AND
 (f.kind='xml' OR f.origin IN ('API RFB','API CGIBS') OR ?='all')
 ), origins AS (
 SELECT doc,count(DISTINCT CASE WHEN kind='xml' AND role IN ('emitido','recebido') THEN origin END) xml_sources,
 count(DISTINCT CASE WHEN kind='xml' AND role IN ('emitido','recebido') THEN fingerprint END)>1 xml_variants,
 {any_flag}(channel='dfe') from_dfe,{any_flag}(channel='adn') from_adn,{any_flag}(channel='client') from_client
 FROM evidence GROUP BY doc
 ), reference_rows AS (
 SELECT evidence.*,ROW_NUMBER() OVER (PARTITION BY doc, CASE WHEN kind='xml' AND role IN ('emitido','recebido')
 THEN 1 ELSE 0 END ORDER BY {xml_order}) AS xml_rank FROM evidence
 ), ranked AS (
 SELECT reference_rows.* ,
 DENSE_RANK() OVER (PARTITION BY role,identity ORDER BY changed DESC) AS ranking
 FROM reference_rows WHERE period=(SELECT pa FROM scope)
 AND (kind<>'xml' OR role NOT IN ('emitido','recebido') OR xml_rank=1)
 ), current AS (
 SELECT doc,role,identity,min(data) data,min(hash) source_hash,COUNT(DISTINCT fingerprint)>1 conflict,
 max(acquired) acquired, {origins} origin
 FROM ranked WHERE ranking=1 GROUP BY doc,role,identity
 ), cancels AS (
 SELECT DISTINCT r.doc FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 WHERE f.company_id=? AND f.env=? AND r.role='cancelamento'
 ), service_alerts AS (
 SELECT DISTINCT CASE WHEN {source_kind}='event' THEN {source_key} ELSE {substituted_key} END AS doc
 FROM operations o WHERE o.company_id=? AND o.scope='service-source-v2' AND {source_env}=?
 AND ({source_kind}='event' OR ({source_problem}='' AND {substituted_key} IS NOT NULL AND {substituted_key}<>''))
 ), positions AS (
 SELECT current.doc,
 max(CASE WHEN role IN ('emitido','recebido') THEN source_hash END) xml_hash,
 max(CASE WHEN role IN ('emitido','recebido') THEN role END) direction,
 max(CASE WHEN role IN ('emitido','recebido') THEN {number} END) number,
 max(CASE WHEN role IN ('emitido','recebido') THEN {cbs} END) xml_cbs,
 max(CASE WHEN role IN ('emitido','recebido') THEN {ibs} END) xml_ibs,
 sum(CASE WHEN role='debito' THEN {cbs_apurado} END) debit,
 sum(CASE WHEN role='debito' THEN {cbs_saldoDevedor} END) due,
 sum(CASE WHEN role='credito' THEN {cbs_apurado} END) credit,
 sum(CASE WHEN role='credito' THEN {cbs_apropriacao_apropriado} END) appropriated,
 sum(CASE WHEN role='ibs' THEN {DEBITO_EM_ABERTO} END) ibs_change,
 sum(CASE WHEN role='pagamento' THEN {principal} END) payments,
 sum(CASE WHEN role='recolhimento' THEN {principal} END) collections,
 {any_flag}(role='debito') has_debit,
 {any_flag}(role='credito') has_credit,
 {any_flag}(role='pagamento') has_payment,
 {any_flag}(role='recolhimento') has_collection,
 {any_flag}(role='ibs') has_ibs,({any_flag}(conflict) OR count(DISTINCT CASE WHEN role IN ('emitido','recebido') THEN role END)>1) conflict,
 {any_flag}(cancels.doc IS NOT NULL) cancelled,
 {any_flag}(service_alerts.doc IS NOT NULL) service_event,
 max(acquired) acquired,{origins} origin
 FROM current LEFT JOIN cancels ON current.doc=cancels.doc
 LEFT JOIN service_alerts ON current.doc=service_alerts.doc GROUP BY current.doc
 ), compared AS (
 SELECT positions.*, origins.xml_sources, origins.xml_variants, origins.from_dfe, origins.from_adn, origins.from_client,
 EXISTS (SELECT 1 FROM documents d WHERE d.company_id=? AND ?='beta-producao'
   AND d.key=positions.doc AND d.status='booked'
   AND coalesce({book_env},'1')='1'
   AND ((positions.direction='emitido' AND d.direction='outgoing')
        OR (positions.direction='recebido' AND d.direction='incoming'))) AS already_booked,
 CASE WHEN conflict THEN 'Conflito de versões' WHEN cancelled THEN 'Cancelamento recebido'
 WHEN service_event THEN 'Evento de NFS-e em revisão'
 WHEN direction IS NULL THEN 'Somente no extrato' WHEN debit IS NULL AND credit IS NULL THEN 'Aguardando CBS'
 WHEN xml_cbs IS NULL THEN 'Sem destaque comparável'
 WHEN (direction='emitido' AND debit IS NOT NULL AND credit IS NULL) OR
      (direction='recebido' AND credit IS NOT NULL AND debit IS NULL) THEN
 CASE WHEN xml_cbs=coalesce(debit,credit) THEN 'Valores coincidentes' ELSE 'Diferença de valor' END
 ELSE 'Conferir natureza' END AS status FROM positions JOIN origins ON origins.doc=positions.doc)
"""


def positions_sql(conn):
    fields={}
    for key in ('number','cbs','ibs','cbs.apurado','cbs.saldoDevedor','cbs.apropriacao.apropriado','DEBITO_EM_ABERTO','principal'):
        path=json.dumps(key) if '.' in key else key
        pg="(data::jsonb ->> '"+key+"')"
        fields[key.replace('.','_')]=dialect(conn,"json_extract(data,'$."+path+"')",pg if key=='number' else pg+'::bigint')
    for name, key in (('source_kind','kind'),('source_key','access_key'),('source_env','environment'),
                      ('source_problem','problem'),('substituted_key','service.substituted_key')):
        pg = "o.result_json::jsonb #>> '{" + key.replace('.', ',') + "}'"
        fields[name] = dialect(conn, "json_extract(o.result_json,'$." + key + "')", pg)
    return POSITIONS.format(**fields,xml_order=XML_ORDER,origins=dialect(conn,'group_concat(DISTINCT origin)',"string_agg(DISTINCT origin,',')"),
        any_flag=dialect(conn,'max','bool_or'),
        provider=dialect(conn,"json_extract(o.result_json,'$.provider')","o.result_json::jsonb ->> 'provider'"),
        book_env=dialect(conn,"json_extract(d.extra_json,'$.environment')","d.extra_json::jsonb ->> 'environment'"))


def panel(conn, cid, env, pa, page=1, query="", status="", source="api", channel="all", direction="", overview=False):
    if source not in ("api", "all") or channel not in ("all", "dfe", "adn", "client"):
        raise DomainError("Fonte de posição inválida.")
    params = (cid, environment(env), period(pa), source, cid, env, cid, "1" if env == "beta-producao" else "2", cid, env)
    channel_filter = {"all": "1=1", "dfe": "from_dfe", "adn": "from_adn", "client": "from_client"}[channel]
    if page < 1 or page > 1000000 or len(query) > 120 or len(status) > 40:
        raise DomainError("Filtro inválido.")
    if direction not in ("", "recebido", "emitido", "indefinido"):
        raise DomainError("Direção inválida.")
    positions=positions_sql(conn)
    totals = dict(
        conn.execute(
            positions
            + """
      SELECT COUNT(*) documents,
      COUNT(CASE WHEN xml_hash IS NULL THEN 1 END) missing_xml,
      COUNT(CASE WHEN xml_sources>1 THEN 1 END) multiple_sources,
      COUNT(CASE WHEN already_booked THEN 1 END) booked_documents,
      SUM(CASE WHEN NOT conflict THEN payments END) payments,
      SUM(CASE WHEN NOT conflict THEN collections END) collections,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND NOT service_event AND NOT already_booked AND direction='emitido' THEN xml_cbs END) xml_issued,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND NOT service_event AND NOT already_booked AND direction='recebido' THEN xml_cbs END) xml_received,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND NOT service_event AND NOT already_booked AND direction='emitido' THEN xml_ibs END) ibs_issued,
      SUM(CASE WHEN NOT cancelled AND NOT conflict AND NOT service_event AND NOT already_booked AND direction='recebido' THEN xml_ibs END) ibs_received,
      SUM(CASE WHEN NOT conflict THEN due END) due,
      SUM(CASE WHEN NOT conflict THEN appropriated END) appropriated,
      SUM(CASE WHEN NOT conflict THEN ibs_change END) ibs_change,
      COUNT(CASE WHEN status='Diferença de valor' THEN 1 END) differences,
      COUNT(CASE WHEN has_debit THEN 1 END) debit_returns,
      COUNT(CASE WHEN has_credit THEN 1 END) credit_returns,
      COUNT(CASE WHEN has_payment THEN 1 END) payment_returns,
      COUNT(CASE WHEN has_collection THEN 1 END) collection_returns,
      COUNT(CASE WHEN has_ibs THEN 1 END) ibs_returns FROM compared WHERE """ + channel_filter,
            params,
        ).fetchone()
    )
    where = " FROM compared WHERE (instr(doc,?)>0 OR instr(coalesce(number,''),?)>0) AND (?='' OR status=?)"
    if getattr(conn,"backend","")=="postgresql": where=where.replace("instr(","strpos(")
    where += " AND " + channel_filter
    args = params + (query, query, status, status)
    if direction == "indefinido":
        where += " AND direction IS NULL"
    elif direction:
        where += " AND direction=?"
        args += (direction,)
    summary = {}
    rows = []
    if overview:
        # Both summaries read the same recorte, without querying or enriching a document page.
        recorte = positions + ", recorte AS (SELECT * FROM compared WHERE " + channel_filter + ")"
        summary["distribution"] = [
            dict(r) for r in conn.execute(
                recorte + " SELECT direction,status,count(*) count FROM recorte GROUP BY direction,status",
                params,
            )
        ]
        summary["priorities"] = [
            dict(r) for r in conn.execute(
                recorte + """
                SELECT doc,number,direction,status,from_dfe,from_adn,from_client FROM recorte
                WHERE status IN ('Diferença de valor','Aguardando CBS')
                ORDER BY CASE WHEN status='Diferença de valor' THEN 0 ELSE 1 END,acquired DESC,doc
                LIMIT 3""",
                params,
            )
        ]
        count = totals["documents"]
    else:
        count = conn.execute(positions + "SELECT count(*)" + where, args).fetchone()[0]
        rows = [
            dict(r)
            for r in conn.execute(
                positions + "SELECT *" + where + " ORDER BY acquired DESC,doc LIMIT 50 OFFSET ?",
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
            extra = json.loads(d["extra_json"])
            if extra.get("environment") == "2":
                continue
            status_book = "cancelado" if extra.get("book_cancellation") else d["status"]
            booked.setdefault(d["key"], []).append(
                dict(id=d["id"], period=d["period"], status=status_book)
            )
        calculated = {}
        for e in conn.execute(f"""SELECT DISTINCT r.doc,e.sha,e.result FROM rtc_rows r
            JOIN rtc_files f ON f.id=r.file_id JOIN intake_evaluations e
            ON e.company_id=f.company_id AND e.env=f.env AND e.sha=f.hash
            WHERE f.company_id=? AND f.env=? AND r.doc IN ({marks})""",(cid,env,*keys)):
            calculated[(e["doc"],e["sha"])] = json.loads(e["result"])
        for r in rows:
            evaluation=calculated.get((r["doc"],r["xml_hash"]),[])
            for tax in ("CBS","IBS"):
                items=[x["amount"] for x in evaluation if x["tax"]==tax]
                r["estimated_"+tax.lower()]=sum(items) if items and None not in items and not r["cancelled"] and not r["conflict"] and not r["service_event"] else None
            r["books"] = booked.get(r["doc"], []) if env == "beta-producao" else []
    jobs = [
        dict(r)
        for r in conn.execute(
            """SELECT r.id,r.kind,r.state,r.ticket,r.created,r.detail,
                     (SELECT max(f.acquired) FROM rtc_files f
                       WHERE f.company_id=r.company_id AND f.env=r.env AND f.kind=r.kind
                         AND f.origin='API RFB' AND f.ticket=r.ticket) AS last_return
                  FROM rtc_requests r
                  WHERE r.company_id=? AND r.env=? ORDER BY r.id DESC LIMIT 12""",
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
        **summary,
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
