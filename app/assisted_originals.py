"""Reference copy for an access key. Every acquired original stays in the archive."""
from xml.etree import ElementTree as ET

from .core import DomainError, digest
from .importers import _xml_tree

# Official acquisition precedes relayed copies. At equal priority the first receipt
# stays selected across retries. Both SQL queries use this same ordering.
XML_ORDER = "CASE WHEN origin IN ('ADN','recepção') THEN 0 ELSE 1 END, file_id"


def fiscal_fingerprint(raw):
    """Compare document content independently of transport envelopes, signatures and indentation."""
    root = _xml_tree(raw)
    nodes = {"{http://www.sped.fazenda.gov.br/nfse}NFSe": "infNFSe",
             "{http://www.portalfiscal.inf.br/nfe}nfeProc": "NFe/infNFe",
             "{http://www.portalfiscal.inf.br/cte}cteProc": "CTe/infCte"}
    path = nodes.get(root.tag)
    if not path:
        return digest(raw)
    ns = root.tag.rsplit("}", 1)[0] + "}"
    node = root.find("/".join(ns + name for name in path.split("/")))
    if node is None:
        return digest(raw)
    normalized = ET.canonicalize(ET.tostring(node, encoding="unicode"), rewrite_prefixes=True,
                                 strip_text=True, exclude_tags={"{http://www.w3.org/2000/09/xmldsig#}Signature"})
    return digest(normalized.encode("utf-8"))


def reference_xml(conn, cid, env, doc):
    from .intake import xml_environment
    candidates = conn.execute(f"""SELECT f.id file_id, f.origin, f.hash
        FROM rtc_files f JOIN rtc_rows r ON r.file_id=f.id
        WHERE f.company_id=? AND f.env=? AND r.doc=? AND f.kind='xml'
        AND r.role IN ('emitido','recebido') ORDER BY {XML_ORDER.replace('origin', 'f.origin')}""",
        (cid, env, doc))
    reason = 'Sem XML completo para visualização neste recorte.'
    for item in candidates:
        raw = bytes(conn.execute('SELECT raw FROM rtc_files WHERE id=? AND company_id=? AND env=?',
                                 (item['file_id'], cid, env)).fetchone()['raw'])
        if not raw or digest(raw) != item['hash']:
            reason = 'O XML original não está íntegro.'
            continue
        try:
            root = _xml_tree(raw)
        except ValueError:
            reason = 'XML original inválido.'
            continue
        if xml_environment(root) != env:
            reason = 'O ambiente do XML original diverge do recorte selecionado.'
            continue
        nfe, cte, nfse = ('{http://www.portalfiscal.inf.br/nfe}', '{http://www.portalfiscal.inf.br/cte}',
                          '{http://www.sped.fazenda.gov.br/nfse}')
        if root.tag == nfe + 'nfeProc':
            info = root.find(f'{nfe}NFe/{nfe}infNFe')
            valid = (info is not None and info.get('Id') == 'NFe' + doc and info.get('versao') == '4.00'
                     and info.findtext(f'{nfe}ide/{nfe}mod') in {'55', '65'})
        elif root.tag == cte + 'cteProc':
            info = root.find(f'{cte}CTe/{cte}infCte')
            valid = (info is not None and info.get('Id') == 'CTe' + doc and info.get('versao') == '4.00'
                     and info.findtext(f'{cte}ide/{cte}mod') == '57')
        elif root.tag == nfse + 'NFSe':
            info = root.find(nfse + 'infNFSe')
            valid = info is not None and info.get('Id') == 'NFS' + doc and root.get('versao') in {'1.00', '1.01'}
        else:
            valid = False
        if valid:
            return raw, item['hash']
        reason = 'O XML não contém um documento completo com a chave e o modelo selecionados.'
    raise DomainError(reason, 422, 'source_unavailable')
