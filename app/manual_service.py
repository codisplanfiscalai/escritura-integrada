"""Manual NFS-e records participate in the same fiscal identity and service books as XML."""
import json
import re

from .core import DomainError, company_row, decimal_text, iso_date, money, select_one, text
from .fiscal_sales_accounting import ensure_sales_open
from .permissions import require
from .reception import ensure_reception_open
from .service_register import establishments

AMOUNTS = {
    'base': 'vBC', 'iss': 'vISSQN', 'iss_withheld': 'vISSRetido', 'net': 'vLiq',
    'inss': 'vRetCP', 'irrf': 'vRetIRRF', 'csll': 'vRetCSLL', 'pis': 'vRetPIS', 'cofins': 'vRetCOFINS',
    'discount_unconditional': 'vDescIncond', 'deductions': 'vCalcDR',
}


def payload_for(conn, cid, body):
    company = company_row(conn, cid)
    direction = body.get('direction')
    if direction not in ('outgoing','incoming'):
        raise DomainError('Selecione serviços prestados ou tomados.')
    target = body.get('target') or company['tax_id']
    registered = establishments(conn,cid)
    if not isinstance(target,str) or target not in registered:
        raise DomainError('Selecione um estabelecimento ativo da empresa.')
    partner = text(body.get('partner_name'),'Contraparte',True,180)
    tax_id = re.sub(r'[.\-/\s]','',text(body.get('partner_tax_id'),'CPF/CNPJ',True,18)).upper()
    if not re.fullmatch(r'[0-9]{11}|[0-9A-Z]{12}[0-9]{2}',tax_id) or tax_id == target:
        raise DomainError('Informe o CPF/CNPJ da contraparte, diferente do estabelecimento.')
    key = text(body.get('key'),'Chave da NFS-e',False,150).upper()
    if key and not re.fullmatch(r'[0-9A-Z]+',key):
        raise DomainError('Informe a chave ou o código de verificação sem símbolos.')
    municipality = text(body.get('municipality'),'Município de incidência',True,7)
    if not re.fullmatch(r'[0-9]{7}',municipality):
        raise DomainError('Informe o código IBGE de sete dígitos do município de incidência.')
    day = iso_date(body.get('posting_date'),'Escrituração')
    issue = iso_date(body.get('issue_date'),'Emissão')
    competence = iso_date(body.get('declared_competence'),'Competência do serviço')
    if day[:7] < competence[:7]:
        raise DomainError('A escrituração deve pertencer à competência do serviço ou a uma posterior.')
    ensure_reception_open(conn,cid,day)
    ensure_sales_open(conn,cid,day[:7],'fiscal')
    total = decimal_text(money(body.get('total'),'Valor do serviço'))
    raw_values = body.get('amounts',{})
    if not isinstance(raw_values,dict) or set(raw_values)-set(AMOUNTS):
        raise DomainError('Valores de serviços inválidos.')
    values = {k:decimal_text(money(v,k)) for k,v in raw_values.items() if v not in ('',None)}
    mode = body.get('iss_mode','')
    if mode not in ('','1','2','3'):
        raise DomainError('Selecione o responsável pelo ISS retido.')
    if mode == '1' and money(values.get('iss_withheld','0.00')) != 0:
        raise DomainError('Informe o responsável para registrar ISS retido.')
    if mode in ('2','3') and 'iss_withheld' not in values:
        raise DomainError('Informe o valor do ISS retido, inclusive se for zero.')
    if values.get('iss_withheld') and money(values['iss_withheld']) > 0 and mode not in ('2','3'):
        raise DomainError('Informe o responsável para registrar ISS retido.')
    own = {'tax_id':target,'name':company['name']}
    other = {'tax_id':tax_id,'name':partner}
    issuer,recipient = (own,other) if direction=='outgoing' else (other,own)
    if registered[target] is not None:
        own['name'] = conn.execute('SELECT name FROM masters WHERE id=? AND company_id=?',(registered[target],cid)).fetchone()[0]
    service = {'target':target,'declared_competence':competence,'municipality':municipality,
        'service_code':text(body.get('service_code'),'Código do serviço',True,80),
        'description':text(body.get('description'),'Descrição do serviço',True,2000),
        'declared':{'gross':total,**values},'iss_mode':mode,
        'iss_responsible':{'1':'não aplicável','2':'tomador','3':'intermediário'}.get(mode),
        'manual':True}
    # Short municipal verification codes do not share the national key namespace.
    if key and len(key)!=50:
        service['verification_code'] = key
        key = ''
    taxes = {'ISS.'+AMOUNTS[k]:v for k,v in values.items() if k not in ('inss','irrf','csll','pis','cofins')}
    taxes.update({{'inss':'INSS','irrf':'IRRF','csll':'CSLL','pis':'PIS','cofins':'COFINS'}[k]+'.'+AMOUNTS[k]:v
                  for k,v in values.items() if k in ('inss','irrf','csll','pis','cofins')})
    if mode:
        taxes['ISS.tpRetISSQN'] = mode
    return {'model':'NFSE','document_type':'service','environment':'1','direction':direction,
        'number':text(body.get('number'),'Número da nota',True,50),
        'series':text(body.get('series'),'Série',False,30),'issue_date':issue,'posting_date':day,
        'partner_name':partner,'partner_tax_id':tax_id,'cfop':'','key':key,'total':total,'taxes':taxes,'items':[],
        'issuer':issuer,'recipient':recipient,'establishment_id':registered[target],
        'declared_competence':competence,'service_bookkeeping':service,
        'source':{'type':'manual','description':'Lançamento manual de NFS-e'}}


def save(core,cid,uid,actor,body,item_id=None,check_date=None):
    action = 'create' if item_id is None else 'edit'
    with core.db.transaction() as conn:
        require(conn,uid,cid,'fiscal.documents',action)
        payload = payload_for(conn,cid,body)
        if item_id is None:
            return core._create_document(conn,cid,payload,actor)
        old = select_one(conn,'documents',cid,item_id)
        if check_date:
            check_date(old['period'])
        if old['model'] != 'NFSE' or old['source_hash'] or not json.loads(old['extra_json']).get('service_bookkeeping',{}).get('manual'):
            raise DomainError('Edição manual disponível para notas lançadas manualmente.',409,'service_manual_only')
        if old['status']=='booked' or old['journal_id']:
            raise DomainError('Reverta a escrituração antes de editar a nota manual.',409,'document_booked')
        ensure_reception_open(conn,cid,old['posting_date'])
        ensure_sales_open(conn,cid,old['period'],'fiscal')
        return core.update_document(cid,item_id,payload | {'reason':body.get('reason') or 'Revisão do lançamento manual de serviço.',
            'version':body.get('version')},actor,_conn=conn,_manual_service=True)
