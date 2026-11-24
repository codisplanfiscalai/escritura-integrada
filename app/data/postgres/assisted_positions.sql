
 WITH ranked AS (
 SELECT r.*,f.origin,f.hash,f.ticket,f.acquired,
 DENSE_RANK() OVER (PARTITION BY r.role,r.identity ORDER BY r.changed DESC) AS ranking
 FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 WHERE f.company_id=? AND f.env=? AND r.period=? AND
 (f.kind='xml' OR f.origin IN ('API RFB','API CGIBS') OR ?='all')
 ), current AS (
 SELECT doc,role,identity,min(data) data,COUNT(DISTINCT fingerprint)>1 conflict,
 max(acquired) acquired, string_agg(DISTINCT origin,',') origin
 FROM ranked WHERE ranking=1 GROUP BY doc,role,identity
 ), cancels AS (
 SELECT DISTINCT r.doc FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
 WHERE f.company_id=? AND f.env=? AND r.role='cancelamento'
 ), positions AS (
 SELECT current.doc,
 max(CASE WHEN role IN ('emitido','recebido') THEN role END) direction,
 max(CASE WHEN role IN ('emitido','recebido') THEN (data::jsonb ->> 'number') END) number,
 max(CASE WHEN role IN ('emitido','recebido') THEN (data::jsonb ->> 'cbs')::bigint END) xml_cbs,
 max(CASE WHEN role IN ('emitido','recebido') THEN (data::jsonb ->> 'ibs')::bigint END) xml_ibs,
 sum(CASE WHEN role='debito' THEN (data::jsonb ->> 'cbs.apurado')::bigint END) debit,
 sum(CASE WHEN role='debito' THEN (data::jsonb ->> 'cbs.saldoDevedor')::bigint END) due,
 sum(CASE WHEN role='credito' THEN (data::jsonb ->> 'cbs.apurado')::bigint END) credit,
 sum(CASE WHEN role='credito' THEN (data::jsonb ->> 'cbs.apropriacao.apropriado')::bigint END) appropriated,
 sum(CASE WHEN role='ibs' THEN (data::jsonb ->> 'DEBITO_EM_ABERTO')::bigint END) ibs_change,
 sum(CASE WHEN role='pagamento' THEN (data::jsonb ->> 'principal')::bigint END) payments,
 sum(CASE WHEN role='recolhimento' THEN (data::jsonb ->> 'principal')::bigint END) collections,
 bool_or(role='ibs') has_ibs,(bool_or(conflict) OR count(DISTINCT CASE WHEN role IN ('emitido','recebido') THEN role END)>1) conflict,
 bool_or(cancels.doc IS NOT NULL) cancelled,
 max(acquired) acquired,string_agg(DISTINCT origin,',') origin
 FROM current LEFT JOIN cancels ON current.doc=cancels.doc GROUP BY current.doc
 ), compared AS (
 SELECT *,CASE WHEN conflict THEN 'Conflito de versões' WHEN cancelled THEN 'Cancelamento recebido'
 WHEN direction IS NULL THEN 'Somente no extrato' WHEN debit IS NULL AND credit IS NULL THEN 'Aguardando CBS'
 WHEN xml_cbs IS NULL THEN 'Sem destaque comparável'
 WHEN (direction='emitido' AND debit IS NOT NULL AND credit IS NULL) OR
      (direction='recebido' AND credit IS NOT NULL AND debit IS NULL) THEN
 CASE WHEN xml_cbs=coalesce(debit,credit) THEN 'Valores coincidentes' ELSE 'Diferença de valor' END
 ELSE 'Conferir natureza' END AS status FROM positions)
