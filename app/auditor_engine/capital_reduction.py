"""Documentary arithmetic only, never an entitlement or a posting.

NT 2025.002 v1.62, UB16a-c, UB35-10, UB54-10, UB54a-10, UB67-10.
The reduction is a currency amount, not a rate; each tax has its own base.
"""
from decimal import Decimal, ROUND_HALF_UP
import re

NS = {'n': 'http://www.portalfiscal.inf.br/nfe'}
SOURCE = 'https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?AspxAutoDetectCookieSupport=1&conteudo=jSbrC2dPO8M%3D'
REGULAR = {'IBSCBS', 'CST', 'cClassTrib', 'gIBSCBS', 'vBC', 'gIBSUF', 'pIBSUF',
           'vIBSUF', 'gIBSMun', 'pIBSMun', 'vIBSMun', 'vIBS', 'gCBS', 'pCBS', 'vCBS',
           'gRedBC', 'vRedBCIBS', 'vRedBCCBS'}


def capital_evidence(det, model, issued_on):
    def nodes(path):
        return det.xpath(path, namespaces=NS)

    def values(path):
        return [(x.text or '').strip() for x in nodes(path)]

    flag = values('./n:prod/n:indBemMovelUsado')
    root = './n:imposto/n:IBSCBS/n:gIBSCBS'
    groups = nodes(root+'/n:gRedBC')
    all_groups = nodes('./n:imposto/n:IBSCBS//n:gRedBC')
    if not flag and not all_groups:
        return None
    code = flag[0] if len(flag) == 1 else None
    evidence = {
        'indBemMovelUsado': code,
        'indicator_values': flag,
        'operation': {'1': 'Bem móvel usado', '2': 'Venda de bem de capital',
                      '3': 'Revenda de bem de capital'}.get(code, 'Indicador não identificado'),
        'references': [{'access_key': (x.findtext('n:chaveAcesso', namespaces=NS) or '').strip() or None,
                        'item_number': (x.findtext('n:nItem', namespaces=NS) or '').strip() or None}
                       for x in nodes('./n:DFeReferenciado')],
        'benefit_validated': False,
        'scope': 'evidence_only',
        'source': SOURCE,
    }
    if code == '1' and len(flag) == 1 and not all_groups:
        return evidence
    issues = []
    if len(flag) != 1 or code not in {'2', '3'}:
        issues.append('Indicador ausente, duplicado ou incompatível com redução de base de bem de capital.')
    if model != '55':
        issues.append('Grupo de redução de base de bem de capital não previsto neste modelo.')
    if len(groups) != 1 or len(all_groups) != 1:
        issues.append('Grupo gRedBC ausente, duplicado ou fora da posição esperada.')
    fields = {
        'vBC': values(root+'/n:vBC'),
        'vRedBCIBS': values(root+'/n:gRedBC/n:vRedBCIBS'),
        'vRedBCCBS': values(root+'/n:gRedBC/n:vRedBCCBS'),
    }
    evidence['declared'] = {k: v[0] if len(v)==1 else None for k,v in fields.items()}
    evidence['raw_fields'] = fields
    if not fields['vRedBCIBS'] and not fields['vRedBCCBS']:
        issues.append('Nenhuma redução informada; campo omitido não equivale a zero informado.')
    for name, group, rate, amount in [('IBS UF','gIBSUF','pIBSUF','vIBSUF'),
                                      ('IBS Município','gIBSMun','pIBSMun','vIBSMun'),
                                      ('CBS','gCBS','pCBS','vCBS')]:
        fields[rate] = values(root+'/n:'+group+'/n:'+rate)
        fields[amount] = values(root+'/n:'+group+'/n:'+amount)
    fields['vIBS'] = values(root+'/n:vIBS')
    decimals = {}
    for name, raw in fields.items():
        if not raw and name in {'vRedBCIBS','vRedBCCBS'}:
            continue  # NT: omitido vale zero apenas na fórmula, não na evidência.
        pattern = r'\d{1,3}(?:\.\d{1,4})?' if name.startswith('p') else r'\d{1,13}(?:\.\d{1,2})?'
        if len(raw)!=1 or not re.fullmatch(pattern,raw[0]):
            issues.append(name+': valor ausente, duplicado ou inválido.')
        else:
            decimals[name] = Decimal(raw[0])
    for tag in ('vRedBCIBS','vRedBCCBS'):
        if tag in decimals and 'vBC' in decimals and decimals[tag] > decimals['vBC']:
            issues.append(tag+': redução superior à base declarada.')
    extra = sorted({x.tag.rsplit('}',1)[-1] for group in nodes('./n:imposto/n:IBSCBS')
                    for x in group.iter() if isinstance(x.tag,str)} - REGULAR)
    if extra:
        issues.append('Outros grupos exigem cálculo específico: '+', '.join(extra))
    if issued_on and issued_on.isoformat()[:7] in {'2027-01','2027-02'}:
        evidence['period_note'] = 'Competência da emissão em teste: sem saldo exigível ou crédito transportável.'
    evidence['issues'] = issues
    if issues:
        evidence['scope'] = 'not_recalculated'
        return evidence
    quant = lambda value: value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    base = decimals['vBC']
    ibs_base = base-decimals.get('vRedBCIBS',Decimal(0))
    cbs_base = base-decimals.get('vRedBCCBS',Decimal(0))
    expected = {'vIBSUF': quant(ibs_base*decimals['pIBSUF']/100),
                'vIBSMun': quant(ibs_base*decimals['pIBSMun']/100),
                'vCBS': quant(cbs_base*decimals['pCBS']/100)}
    expected['vIBS'] = expected['vIBSUF']+expected['vIBSMun']
    evidence['scope'] = 'declared_arithmetic_only'
    evidence['effective_bases'] = {'IBS': str(quant(ibs_base)), 'CBS': str(quant(cbs_base))}
    evidence['comparison'] = {
        tag: {'original': str(quant(decimals[tag])), 'recalculated': str(value),
              'difference': str(quant(decimals[tag]-value)),
              'within_tolerance': abs(decimals[tag]-value) <= Decimal('0.01')}
        for tag,value in expected.items()
    }
    return evidence
