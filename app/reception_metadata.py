"""Read-only acervo metadata; original XML and bookkeeping dates are never changed.

NF-e: infNFe/emit,dest. NFS-e: infNFSe/DPS/infDPS/prest,toma,interm
(NT 008/2026 DANFSe field mapping). Missing/ambiguous identities stay unknown.
"""
import re
from .importers import _xml_tree
NFE='http://www.portalfiscal.inf.br/nfe'
NFSE='http://www.sped.fazenda.gov.br/nfse'

def path(root,value,namespace):
    return root.findall('/'.join('{'+namespace+'}'+p for p in value.split('/')))

def text(root,value,namespace):
    nodes=path(root,value,namespace)
    return nodes[0].text.strip() if len(nodes)==1 and nodes[0].text and len(nodes[0].text)<=256 else ''

def identity(root,namespace):
    nodes=root.findall('{'+namespace+'}CNPJ')+root.findall('{'+namespace+'}CPF')
    if len(nodes)!=1 or not nodes[0].text:return ''
    value=nodes[0].text.strip()
    return value if re.fullmatch(r'(?:[0-9A-Z]{12}[0-9]{2}|[0-9]{11})',value) else ''

def classify(raw,provider,target):
    return classify_tree(_xml_tree(raw),provider,target)

def event_metadata(root, namespace):
    if namespace == NFE:
        schemas = {
            '{'+NFE+'}resEvento': [''],
            '{'+NFE+'}procEventoNFe': ['evento/infEvento', 'retEvento/infEvento'],
        }
        paths = schemas.get(root.tag, [])
        key_tag, code_tag, pattern = 'chNFe', 'tpEvento', r'[0-9A-Z]{44}'
    else:
        paths = ['infEvento', 'infEvento/pedRegEvento/infPedReg'] if root.tag == '{'+NFSE+'}evento' else []
        key_tag, code_tag, pattern = 'chNFSe', 'tpEvento', r'[0-9]{50}'
    keys, codes = set(), set()
    for event_path in paths:
        for element in path(root, event_path, namespace) if event_path else [root]:
            key = text(element, key_tag, namespace)
            if re.fullmatch(pattern, key):
                keys.add(key)
            if code := text(element, code_tag, namespace):
                codes.add(code)
            if namespace == NFSE:
                codes.update(child.tag.rsplit('}',1)[-1][1:] for child in element
                             if re.fullmatch(r'\{'+re.escape(NFSE)+r'\}e[0-9]{6}',child.tag))
    return {'event_document_key': next(iter(keys)) if len(keys)==1 else '',
            'event_code': next(iter(codes)) if len(codes)==1 else ''}


def classify_tree(root,provider,target):
    result={'direction':'unknown','company_roles':[]}
    if provider=='nfe_distribution':
        if root.tag in {'{'+NFE+'}resEvento', '{'+NFE+'}procEventoNFe'}:
            return result | event_metadata(root,NFE)
        if root.tag == '{'+NFE+'}resNFe':
            key = text(root,'chNFe',NFE)
            tax_id = identity(root,NFE)
            return result | {'xml_access_key':key if re.fullmatch(r'[0-9A-Z]{44}',key) else '',
                             'direction':'issued' if tax_id==target else 'unknown',
                             'company_roles':['issuer'] if tax_id==target else [],
                             'issuer_tax_id':tax_id,'issuer_name':text(root,'xNome',NFE),
                             'issue_date':text(root,'dhEmi',NFE)}
        infos=path(root,'NFe/infNFe',NFE) if root.tag=='{'+NFE+'}nfeProc' else []
        namespace=NFE;issuer='emit';recipient='dest';intermediary=None
        if len(infos)!=1:return result
        info=infos[0]
        key=info.get('Id','')
        if re.fullmatch(r'NFe[0-9A-Z]{44}',key):result['xml_access_key']=key[3:]
        result['issue_date']=text(info,'ide/dhEmi',namespace) or text(info,'ide/dEmi',namespace)
        result['number']=text(info,'ide/nNF',namespace)
    else:
        if root.tag == '{'+NFSE+'}evento':
            return result | event_metadata(root,NFSE)
        infos=path(root,'infNFSe/DPS/infDPS',NFSE) if root.tag=='{'+NFSE+'}NFSe' else []
        namespace=NFSE;issuer='prest';recipient='toma';intermediary='interm'
        if len(infos)!=1:return result
        info=infos[0]
        result['declared_competence']=text(info,'dCompet',namespace)
        result['issue_date']=text(info,'dhEmi',namespace)
        result['number']=text(root,'infNFSe/nNFSe',namespace)
        national = path(root,'infNFSe',namespace)
        if len(national)==1:
            key=national[0].get('Id','')
            if re.fullmatch(r'NFS[0-9]{50}',key):result['xml_access_key']=key[3:]
    parties={}
    for role,field in [('issuer',issuer),('recipient',recipient),('intermediary',intermediary)]:
        if not field:continue
        nodes=path(info,field,namespace)
        if len(nodes)>1:return {'direction':'unknown','company_roles':[]}
        node=nodes[0] if nodes else None
        value=identity(node,namespace) if node is not None else ''
        parties[role]=value
        if role=='issuer':
            result['issuer_tax_id']=value
            result['issuer_name']=text(node,'xNome',namespace) if node is not None else ''
        if value==target:result['company_roles'].append(role)
    # National XML may keep the legal name in infNFSe/emit instead of DPS/prest.
    # Never borrow a name from another branch or an ambiguous emitter group.
    if provider == 'nfse_adn' and not result.get('issuer_name') and parties.get('issuer'):
        national = path(root, 'infNFSe', NFSE)
        emitters = path(national[0], 'emit', NFSE) if len(national) == 1 else []
        if len(emitters) == 1 and identity(emitters[0], NFSE) == parties['issuer']:
            result['issuer_name'] = text(emitters[0], 'xNome', NFSE)
    emitted='issuer' in result['company_roles']
    received='recipient' in result['company_roles']
    result['direction']='both' if emitted and received else 'issued' if emitted else 'received' if received else 'unknown'
    return result
