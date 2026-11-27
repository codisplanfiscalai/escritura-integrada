"""Indexação retomável de um recibo já confirmado por transação."""

import json
from .assisted_store import BETA, PILOT, xml_file
from .core import DomainError
from .file_store import read_file
from .reception import read_nfe_distribution
from .reception_service import RUN_SCOPE


def backfill(db):
    with db.transaction() as conn:
        from .sql_support import dialect
        state=dialect(conn,"json_extract(o.result_json,'$.state')","o.result_json::jsonb ->> 'state'")
        row = conn.execute(
            f"""SELECT o.company_id,o.key,o.result_json FROM operations o
          LEFT JOIN rtc_receipts r ON r.company_id=o.company_id AND r.receipt=o.key
          WHERE o.scope=? AND r.receipt IS NULL AND {state}='received'
          ORDER BY o.created_at,o.key LIMIT 1""",
            (RUN_SCOPE,),
        ).fetchone()
        if not row:
            return False
        cid, key = row["company_id"], row["key"]
        data = json.loads(row["result_json"])
        issues = 0
        env = BETA if data["environment"] == "production" else PILOT
        try:
            if data["provider"] == "nfe_distribution":
                entries = (
                    read_nfe_distribution(
                        read_file(conn, cid, data["file_id"])["content"]
                    )["entries"]
                    if data["entries"]
                    else []
                )
            else:
                entries = data["entries"]
            for entry in entries:
                try:
                    raw = (
                        entry.get("xml")
                        or read_file(conn, cid, entry["file_id"])["content"]
                    )
                    if data["provider"] == "nfse_adn":
                        xml_file(conn, cid, env, raw, "Recepção fiscal", "ADN", key,
                                 establishment=data.get("target_tax_id"))
                    else:
                        xml_file(conn, cid, env, raw, "Recepção fiscal", "recepção", key)
                except (KeyError, ValueError, DomainError):
                    issues += 1
        except (KeyError, ValueError, DomainError):
            issues += max(1, len(data.get("entries", [])))
        conn.execute("INSERT INTO rtc_receipts VALUES(?,?,?)", (cid, key, issues))
        return True
