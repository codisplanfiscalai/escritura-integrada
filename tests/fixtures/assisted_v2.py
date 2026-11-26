"""Synthetic evidence shared by the assisted assessment API and browser checks."""
import json

from app.assisted_store import BETA, PILOT

PERIOD = "2026-11"
FIRST = "1" * 43 + "0"
SECOND = "1" * 43 + "1"


def seed_assisted_v2(conn, company, other_company):
    def evidence(cid, env, kind, origin, label, rows, stamp="2026-11-26T12:18:00+00:00"):
        file_id = conn.execute(
            """INSERT INTO rtc_files(company_id,env,kind,hash,origin,acquired,raw,ticket,actor)
            VALUES (?,?,?,?,?,?,?,?,?) RETURNING id""",
            (cid, env, kind, label, origin, stamp, b"Evidencia ficticia", label, "fixture"),
        ).fetchone()[0]
        for key, role, fields in rows:
            identity = role + ":" + key
            conn.execute(
                """INSERT INTO rtc_rows(file_id,period,doc,role,identity,changed,fingerprint,data)
                VALUES (?,?,?,?,?,?,?,?)""",
                (file_id, PERIOD, key, role, identity, stamp, label, json.dumps(fields)),
            )

    third = "1" * 43 + "2"
    fourth = "1" * 43 + "3"
    fifth = "1" * 43 + "4"
    extras = [(str(2 * 10**43 + i), "recebido", {"number": str(5000 + i), "cbs": 100}) for i in range(55)]
    xml_time = "2026-11-25T19:40:00+00:00"
    evidence(company, BETA, "xml", "ADN", "xml-recebido", [
        (FIRST, "recebido", {"number": "4108", "cbs": 4962, "ibs": 551}),
        (third, "recebido", {"number": "4191", "cbs": 1134, "ibs": 126}),
        (fourth, "recebido", {"number": "4143", "cbs": 1002}),
        (fifth, "recebido", {"number": "4121", "cbs": 758, "ibs": 84}),
        *extras,
    ], xml_time)
    evidence(company, BETA, "xml", "manual", "xml-emitido", [
        (SECOND, "emitido", {"number": "4072", "cbs": 3580, "ibs": 398}),
    ], xml_time)
    evidence(company, BETA, "xml", "ADN", "cancelamento", [(fifth, "cancelamento", {})])
    evidence(company, BETA, "credito", "API RFB", "creditos", [
        (FIRST, "credito", {"cbs.apurado": 4762, "cbs.apropriacao.apropriado": 45932}),
        (fourth, "credito", {"cbs.apurado": 1002}),
    ])
    evidence(company, BETA, "debito", "API RFB", "debitos", [
        (SECOND, "debito", {"cbs.apurado": 3680}),
    ])
    evidence(company, BETA, "pagamento", "API RFB", "pagamentos", [("9" * 44, "pagamento", {"principal": 0})])
    evidence(company, BETA, "debito", "arquivo manual", "extrato", [("8" * 44, "debito", {"cbs.apurado": 300})])
    evidence(company, PILOT, "xml", "ADN", "homologacao", [
        (FIRST, "recebido", {"number": "9001", "cbs": 300}),
    ], xml_time)
    evidence(other_company, BETA, "xml", "ADN", "outra-empresa", [
        (FIRST, "recebido", {"number": "8001", "cbs": 300}),
    ], xml_time)
