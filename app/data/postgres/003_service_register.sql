-- A booked document remains in documents. The established (company_id,business_key)
-- constraint also covers the environment, establishment and role of national NFS-e.
UPDATE documents
SET business_key = 'nfse:' || (extra_json::jsonb ->> 'environment') || ':' ||
    (CASE WHEN direction='outgoing' THEN extra_json::jsonb #>> '{issuer,tax_id}'
          ELSE extra_json::jsonb #>> '{recipient,tax_id}' END) || ':' || direction || ':' || key
WHERE model='NFSE' AND key <> '' AND extra_json::jsonb ->> 'environment' IN ('1','2')
  AND COALESCE(CASE WHEN direction='outgoing' THEN extra_json::jsonb #>> '{issuer,tax_id}'
                    ELSE extra_json::jsonb #>> '{recipient,tax_id}' END,'') <> '';

CREATE INDEX documents_service_period ON documents(company_id,period,direction,id) WHERE model='NFSE';
CREATE INDEX service_source_by_key ON operations
    (company_id, ((result_json::jsonb)->>'environment'), ((result_json::jsonb)->>'access_key'))
    WHERE scope='service-source-v2';
