"""TXT delimitado de documentos, identificado por assinatura, versão e CNPJ da primeira linha."""

import csv
import io
import re
from .importers import (
    ImportProblem,
    MAX_RECORDS,
    _date,
    _decimal,
    _company_tax,
    _source,
)

FIELDS = (
    "direction",
    "model",
    "number",
    "series",
    "issue_date",
    "partner_name",
    "partner_tax_id",
    "cfop",
    "total",
)


def header(raw):
    text = raw.split(b"\n", 1)[0].rstrip(b"\r").removeprefix(b"\xef\xbb\xbf")
    parts = text.split(b"|")
    if len(parts) != 4 or parts[0] != b"ESCRITURA":
        return None
    try:
        return tuple(p.decode("ascii") for p in parts[1:])
    except UnicodeError:
        return None


def documents(raw, company, name, sha, columns, delimiter):
    prefix = header(raw)
    if not prefix or prefix[2] != _company_tax(company):
        raise ImportProblem(
            "COMPANY_MISMATCH", "CNPJ do TXT diverge do estabelecimento."
        )
    reader = csv.DictReader(
        io.StringIO(raw.decode("utf-8-sig").partition("\n")[2]),
        delimiter=delimiter,
        strict=True,
    )
    if (
        not reader.fieldnames
        or len(set(reader.fieldnames)) != len(reader.fieldnames)
        or set(columns.values()) - set(reader.fieldnames)
    ):
        raise ImportProblem("TXT_HEADER", "Colunas diferentes do leiaute cadastrado.")
    result = []
    for n, row in enumerate(reader, 3):
        if (
            len(result) >= MAX_RECORDS
            or None in row
            or any(row.get(k) is None for k in columns.values())
        ):
            raise ImportProblem(
                "TXT_RECORD", "Quantidade de linhas ou colunas inválida."
            )
        d = {k: row[columns[k]].strip() for k in FIELDS}
        if (
            d["direction"] not in ("incoming", "outgoing")
            or not d["number"]
            or not d["model"]
            or not d["partner_name"]
            or not re.fullmatch(r"\d{4}", d["cfop"])
        ):
            raise ImportProblem(
                "TXT_RECORD", f"Identificação, operação ou CFOP inválido na linha {n}."
            )
        d["issue_date"] = _date(d["issue_date"], "YYYY-MM-DD")
        d["posting_date"] = d["issue_date"]
        d["total"] = _decimal(d["total"], money=True, allow_negative=False)
        d.update(
            key="",
            source=_source(name, prefix[0], n),
            source_hash=sha,
            items=[],
            taxes={},
            company_tax_id=prefix[2],
            review_required=True,
        )
        result.append(d)
    if not result or len({d["issue_date"][:7] for d in result}) != 1:
        raise ImportProblem(
            "TXT_PERIOD", "Envie documentos de uma única competência por TXT."
        )
    return result
