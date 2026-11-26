"""DANFSe v2.0 generated locally from the preserved national NFS-e XML."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, Image, PageTemplate, Paragraph, Table

from .danfse_fonts import registered_fonts
from .nfse_import import node, value

WIDTH, HEIGHT = A4
MARGIN = 3 * mm
BODY = WIDTH - 2 * MARGIN
GRAY = colors.HexColor('#efefef')
DATA = Path(__file__).resolve().parent / 'data'
CONSULTATION = 'https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave='
STATUSES = {'100': 'NFS-e Gerada', '102': 'NFS-e de Decisão Judicial',
            '103': 'NFS-e Avulsa', '107': 'NFS-e MEI'}


def _join(*values, sep=' / '):
    return sep.join(str(v) for v in values if v)


@lru_cache(maxsize=1)
def _municipalities():
    return json.loads((DATA / 'danfse-municipios.json').read_text(encoding='utf-8'))['names']


def _city(code, name='', uf=''):
    localized = _municipalities().get(code, '') if code else ''
    if uf:
        return _join(name or localized.partition(' / ')[0] or code, uf)
    if localized:
        return _join(name or localized.partition(' / ')[0], localized.rpartition(' / ')[2])
    return name or code or ''


def _date(raw):
    if not raw:
        return ''
    try:
        date = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    return date.strftime('%d/%m/%Y %H:%M:%S' if 'T' in raw else '%d/%m/%Y')


def _number(raw, prefix='', suffix=''):
    if not raw:
        return ''
    if not re.fullmatch(r'-?[0-9]{1,18}(?:\.[0-9]{1,8})?', raw):
        return raw
    try:
        amount = Decimal(raw)
        result = f'{amount:,.2f}'.translate(str.maketrans(',.', '.,'))
    except (InvalidOperation, ValueError):
        return raw
    return prefix + result + suffix


def _money(raw):
    return _number(raw, 'R$ ')


def _percent(raw):
    return _number(raw, suffix='%')


def _sum(*raw):
    try:
        present = [item for item in raw if item]
        if present and all(re.fullmatch(r'-?[0-9]{1,18}(?:\.[0-9]{1,8})?', item) for item in present):
            return _money(str(sum(map(Decimal, present))))
    except InvalidOperation:
        pass
    return ''


def _tax_id(raw):
    if re.fullmatch('[0-9]{14}', raw):
        return f'{raw[:2]}.{raw[2:5]}.{raw[5:8]}/{raw[8:12]}-{raw[12:]}'
    if re.fullmatch('[0-9]{11}', raw):
        return f'{raw[:3]}.{raw[3:6]}.{raw[6:9]}-{raw[9:]}'
    return raw


def _qr(key):
    size = 15.2 * mm
    width = BODY / 4 - 4.4
    widget = QrCodeWidget(CONSULTATION + key, x=(width - size) / 2, barLevel='M',
                          barWidth=size, barHeight=size, barBorder=0)
    return Drawing(width, size, widget)


class _Form:
    def __init__(self, fonts):
        content, bold = fonts
        self.content = ParagraphStyle('DANFSeValue', fontName=content, fontSize=7, leading=8)
        self.label = ParagraphStyle('DANFSeLabel', fontName=bold, fontSize=6, leading=7)
        self.heading = ParagraphStyle('DANFSeHeading', fontName=bold, fontSize=7, leading=8)
        self.caption = ParagraphStyle('DANFSeCaption', fontName=content, fontSize=6, leading=7)
        self.title = ParagraphStyle('DANFSeTitle', fontName=bold, fontSize=9, leading=9.4, alignment=1)
        self.row_data, self.commands, self.heights = [], [], []

    def p(self, text, style=None):
        return Paragraph(escape(str(text or '–')).replace('\n', '<br/>'), style or self.content)

    def row(self, *cells, rule=False, height=0):
        row = len(self.row_data)
        data = []
        for cell in cells:
            label, text, *options = cell
            span = options[0] if options else 1
            heading = options[1] if len(options) > 1 else False
            col = len(data)
            data.append(([self.p(label, self.heading if heading else self.label)] if label else [])
                        + ([self.p(text)] if text is not None else []))
            data.extend([''] * (span - 1))
            if span > 1:
                self.commands.append(('SPAN', (col, row), (col + span - 1, row)))
            if heading:
                self.commands.append(('BACKGROUND', (col, row), (col + span - 1, row), GRAY))
        if rule:
            self.commands.append(('LINEABOVE', (0, row), (-1, row), 0.5, colors.black))
        self.row_data.append(data)
        self.heights.append(height)

    def finish(self):
        padding = [('FONTNAME', (0, 0), (-1, -1), self.content.fontName),
                   ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                   ('TOPPADDING', (0, 0), (-1, -1), 1.4),
                   ('BOTTOMPADDING', (0, 0), (-1, -1), 1.2),
                   ('LEFTPADDING', (0, 0), (-1, -1), 2.2),
                   ('RIGHTPADDING', (0, 0), (-1, -1), 2.2)]
        return Table(self.row_data, colWidths=[BODY / 4] * 4, style=padding + self.commands,
                     minRowHeights=self.heights, splitInRow=1)


def _header(form, info, dps, key):
    n = lambda path: value(info, path) or ''
    d = lambda path: value(dps, path) or ''
    env = d('tpAmb')
    status = n('cStat')
    stamp = ('NFS-e SEM VALIDADE JURÍDICA' if env == '2' else
             'TRANSMITIDA E AUTORIZADA · CONFORME XML' if env == '1' and status in STATUSES and key
             else 'REPRODUÇÃO DO XML ARQUIVADO')
    logo = Image(str(DATA / 'danfse-logo.png'), width=113, height=23)
    city = _city(d('cLocEmi') or n('emit/enderNac/cMun'), n('xLocEmi'), n('emit/enderNac/UF'))
    generator = {'1': 'Prefeitura', '2': 'Sistema Nacional'}.get(n('ambGer'), n('ambGer'))
    environment = {'1': 'Produção', '2': 'Produção restrita / Homologação'}.get(env, '')
    header = Table([[logo, [form.p('DANFSe v2.0\nDocumento Auxiliar da NFS-e', form.title),
                      Paragraph(escape(stamp), ParagraphStyle('DANFSeStamp', parent=form.title,
                          textColor=colors.HexColor('#c00000') if env == '2' else colors.black))],
                     [form.p(f'Município: {city}' if city else 'Município: –'),
                      form.p(_join(f'Ambiente gerador: {generator}' if generator else '', environment, sep='\n'),
                             form.caption)]]],
                   colWidths=[BODY / 4, BODY / 2, BODY / 4],
                   style=[('FONTNAME', (0, 0), (-1, -1), form.content.fontName),
                          ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BACKGROUND', (0, 0), (-1, -1), GRAY),
                          ('BOTTOMPADDING', (0, 0), (-1, -1), 2)])
    identity = [
        [[form.p('CHAVE DE ACESSO DA NFS-E', form.heading), form.p(key)], '', '', ''],
        [[form.p(a, form.heading), form.p(b)] for a, b in [
            ('NÚMERO DA NFS-E', n('nNFSe')), ('COMPETÊNCIA DA NFS-E', _date(d('dCompet'))),
            ('DATA E HORA DA EMISSÃO DA NFS-E', _date(n('dhProc')))]] + [''],
        [[form.p(a, form.heading), form.p(b)] for a, b in [
            ('NÚMERO DA DPS', d('nDPS')), ('SÉRIE DA DPS', d('serie')),
            ('DATA E HORA DA EMISSÃO DA DPS', _date(d('dhEmi')))]] + [''],
        [[form.p(a, form.heading), form.p(b)] for a, b in [
            ('EMITENTE DA NFS-E', {'1': 'Prestador', '2': 'Tomador', '3': 'Intermediário'}.get(d('tpEmit'), d('tpEmit'))),
            ('SITUAÇÃO DA NFS-E', STATUSES.get(status, status)),
            ('FINALIDADE', {'0': 'NFS-e regular'}.get(d('IBSCBS/finNFSe'), d('IBSCBS/finNFSe')))]] + [''],
    ]
    commands = [('FONTNAME', (0, 0), (-1, -1), form.content.fontName),
                ('SPAN', (0, 0), (2, 0)), ('SPAN', (3, 0), (3, 3)),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BACKGROUND', (0, 3), (0, 3), GRAY),
                ('LINEABOVE', (0, 0), (-1, 0), 0.5, colors.black),
                ('LEFTPADDING', (0, 0), (-1, -1), 2.2), ('RIGHTPADDING', (0, 0), (-1, -1), 2.2)]
    if key:
        identity[0][3] = [_qr(key), form.p('A autenticidade desta NFS-e pode ser verificada pela leitura deste código QR ou pela consulta da chave de acesso no Portal Nacional da NFS-e.', form.caption)]
    return header, Table(identity, colWidths=[BODY / 4] * 4, style=commands)


def _party(form, info, dps, path, title):
    person = node(dps, path)
    provider = path == 'prest'
    issuer = node(info, 'emit') if provider and value(dps, 'tpEmit') in {'1', None, ''} else None
    if person is None and issuer is None:
        if path == 'IBSCBS/dest' and value(dps, 'IBSCBS/indDest') == '0':
            title = 'O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO'
        else:
            title += ' NÃO IDENTIFICADO NA NFS-e'
        form.row((title, None, 4), rule=True)
        return

    def field(name, alternate=None):
        return ((value(person, name) if person is not None else '') or
                (value(issuer, alternate or name) if issuer is not None else '') or '')

    identifier = field('CNPJ') or field('CPF') or field('NIF')
    city_code = field('end/endNac/cMun', 'enderNac/cMun')
    zip_code = field('end/endNac/CEP', 'enderNac/CEP') or field('end/endExt/cEndPost')
    local = value(info, 'xLocEmi') if issuer is not None and city_code and city_code == value(dps, 'cLocEmi') else ''
    city = _city(city_code, local, field('end/UF', 'enderNac/UF')) or _join(
        field('end/endExt/xCidade'), field('end/endExt/xEstProvReg'))
    address = _join(*(field(f'end/{tag}', f'enderNac/{tag}') for tag in ('xLgr', 'nro', 'xCpl', 'xBairro')), sep=', ')
    form.row((title, None, 1, True), ('CNPJ / CPF / NIF', _tax_id(identifier)),
             ('Inscrição Municipal', field('IM')), ('Telefone', field('fone')), rule=True)
    form.row(('Nome / Nome Empresarial', field('xNome'), 2),
             ('Município / Sigla UF', city or city_code), ('Código IBGE / CEP', _join(city_code, zip_code)))
    form.row(('Endereço', address, 2), ('E-mail', field('email'), 2))
    if provider:
        simple = field('regTrib/opSimpNac')
        regime = field('regTrib/regApTribSN')
        form.row(('Simples Nacional na data de competência',
                  {'1': 'Não optante', '2': 'Optante – MEI', '3': 'Optante – ME/EPP'}.get(simple, simple), 2),
                 ('Regime de Apuração Tributária pelo SN',
                  {'1': 'Tributos federais e municipal pelo Simples Nacional',
                   '2': 'Tributos federais pelo SN e ISSQN pelo regime regular',
                   '3': 'Tributos federais e municipal pelo regime regular'}.get(regime, regime), 2))


def _taxes(form, info, dps):
    n = lambda path: value(info, path) or ''
    d = lambda path: value(dps, path) or ''
    v = lambda tag: n('valores/' + tag)
    mun = lambda tag: d('valores/trib/tribMun/' + tag)
    fed = lambda tag: d('valores/trib/tribFed/' + tag)
    ibs = lambda path: n('IBSCBS/' + path)
    discount = d('valores/vDescCondIncond/vDescIncond')
    retention = mun('tpRetISSQN')
    taxation = mun('tribISSQN')
    susp = mun('exigSusp/tpSusp')
    special = d('prest/regTrib/regEspTrib')
    benefit = v('tpBM')
    immunity = mun('tpImunidade')
    form.row(('TRIBUTAÇÃO MUNICIPAL (ISSQN)', None, 1, True),
             ('Tipo de Tributação do ISSQN', {'1': 'Operação tributável', '2': 'Imunidade',
                '3': 'Exportação de serviço', '4': 'Não incidência'}.get(taxation, taxation)),
             ('Município / Sigla UF / País de Incidência do ISSQN',
              _join(_city(n('cLocIncid'), n('xLocIncid')), mun('cPaisResult')), 2), rule=True)
    form.row(('Regime Especial de Tributação do ISSQN',
              {'0': 'Nenhum', '1': 'Ato cooperado', '2': 'Estimativa', '3': 'Microempresa municipal',
               '4': 'Notário ou registrador', '5': 'Profissional autônomo', '6': 'Sociedade de profissionais',
               '9': 'Outros'}.get(special, special)),
             ('Tipo de Imunidade do ISSQN',
              {'0': 'Tipo não informado na origem', '1': 'Recíproca', '2': 'Templos',
               '3': 'Entidades', '4': 'Livros e periódicos', '5': 'Fonogramas'}.get(immunity, immunity)),
             ('Suspensão da Exigibilidade do ISSQN', {'1': 'Decisão judicial', '2': 'Processo administrativo'}.get(susp, susp)),
             ('Número Processo Suspensão', mun('exigSusp/nProcesso')))
    form.row(('Benefício Municipal', {'1': 'Isenção', '2': 'Redução percentual da base',
                                      '3': 'Redução monetária da base', '4': 'Alíquota diferenciada'}.get(benefit, benefit)),
             ('Cálculo do BM', _money(v('vCalcBM') or mun('BM/vRedBCBM'))),
             ('Total Deduções / Reduções', _sum(d('valores/vDedRed/vDR') or v('vCalcDR'), ibs('valores/vCalcReeRepRes'))),
             ('Desconto Incondicionado', _money(discount)))
    form.row(('BC ISSQN', _money(v('vBC'))), ('Alíquota Aplicada', _percent(v('pAliqAplic'))),
             ('Retenção do ISSQN', {'1': 'Não retido', '2': 'Retido pelo tomador',
                                  '3': 'Retido pelo intermediário'}.get(retention, retention)),
             ('ISSQN Apurado', _money(v('vISSQN'))))
    withholding = fed('piscofins/tpRetPisCofins')
    # The combinations below follow the DANFSe reference. Only present amounts
    # are added; an absent value remains distinguishable from a declared zero.
    pis = fed('piscofins/vPis')
    cofins = fed('piscofins/vCofins')
    social = _sum(fed('vRetCSLL'), pis, cofins) if withholding == '1' else _money(fed('vRetCSLL'))
    form.row(('TRIBUTAÇÃO FEDERAL (EXCETO CBS)', None, 1, True), ('IRRF', _money(fed('vRetIRRF'))),
             ('Contribuição Previdenciária – Retida', _money(fed('vRetCP'))),
             ('Contribuições Sociais – Retidas', social), rule=True)
    year = d('dCompet')[:4]
    if not year.isdigit() or year <= '2026':
        form.row(('PIS – Débito Apuração Própria', _money('0.00' if withholding == '1' else pis)),
                 ('COFINS – Débito Apuração Própria', _money('0.00' if withholding == '1' else cofins)),
                 ('Descrição Contribuições Sociais – Retidas', {
                     '0': 'PIS, COFINS e CSLL não retidos', '1': 'PIS e COFINS retidos', '2': 'PIS e COFINS não retidos',
                     '3': 'PIS, COFINS e CSLL retidos', '4': 'PIS e COFINS retidos; CSLL não retida',
                     '5': 'PIS retido', '6': 'COFINS retida', '7': 'COFINS e CSLL retidas',
                     '8': 'CSLL retida', '9': 'PIS e CSLL retidos',
                 }.get(withholding, withholding), 2))

    def classification(tag):
        return d('IBSCBS/valores/trib/gIBSCBS/' + tag) or d('IBSCBS/valores/trib/' + tag)

    form.row(('TRIBUTAÇÃO IBS / CBS', None, 1, True),
             ('CST / cClassTrib', _join(classification('CST'), classification('cClassTrib'))),
             ('Indicador de Operação / Código IBGE / Município / Sigla UF',
              _join(d('IBSCBS/cIndOp'), ibs('cLocalidadeIncid'), _city(ibs('cLocalidadeIncid'), ibs('xLocalidadeIncid'))), 2), rule=True)
    exclusions = _sum(discount, ibs('valores/vCalcReeRepRes'), v('vISSQN'), pis, cofins) if node(info, 'IBSCBS') is not None else ''
    form.row(('Exclusões e Reduções da Base de Cálculo', exclusions),
             ('Base de Cálculo Após Exclusões e Reduções', _money(ibs('valores/vBC'))),
             ('Red. Alíquotas IBS / Red. Alíquota CBS', _join(*(_percent(ibs(f'valores/{path}')) for path in
                ('uf/pRedAliqUF', 'mun/pRedAliqMun', 'fed/pRedAliqCBS')))),
             ('Alíquota – IBS UF / IBS Mun', _join(_percent(ibs('valores/uf/pIBSUF')), _percent(ibs('valores/mun/pIBSMun')))))
    form.row(('Alíquota Efetiva Municipal – IBS', _percent(ibs('valores/mun/pAliqEfetMun'))),
             ('Valor Apurado Municipal – IBS', _money(ibs('totCIBS/gIBS/gIBSMunTot/vIBSMun'))),
             ('Alíquota Efetiva Estadual – IBS', _percent(ibs('valores/uf/pAliqEfetUF'))),
             ('Valor Apurado Estadual – IBS', _money(ibs('totCIBS/gIBS/gIBSUFTot/vIBSUF'))))
    total_ibs = ibs('totCIBS/gIBS/vIBSTot')
    total_cbs = ibs('totCIBS/gCBS/vCBS')
    form.row(('Valor Total Apurado – IBS', _money(total_ibs)),
             ('Alíquota – CBS', _percent(ibs('valores/fed/pCBS'))),
             ('Alíquota Efetiva – CBS', _percent(ibs('valores/fed/pAliqEfetCBS'))),
             ('Valor Total Apurado – CBS', _money(total_cbs)))
    form.row(('VALOR TOTAL DA NFS-E', None, 1, True),
             ('VALOR DA OPERAÇÃO / SERVIÇO', _money(d('valores/vServPrest/vServ'))),
             ('Desconto Incondicionado', _money(discount)),
             ('Desconto Condicionado', _money(d('valores/vDescCondIncond/vDescCond'))), rule=True)
    form.row(('Total das Retenções (ISSQN / Federais)', _money(v('vTotalRet'))),
             ('VALOR LÍQUIDO DA NFS-E', _money(v('vLiq'))), ('Total do IBS/CBS', _sum(total_ibs, total_cbs)),
             ('VALOR LÍQUIDO DA NFS-E + IBS/CBS', _money(ibs('totCIBS/vTotNF')), 1, True))


def render(root):
    fonts = registered_fonts()
    info = node(root, 'infNFSe', True)
    dps = node(info, 'DPS/infDPS', True)
    identifier = info.get('Id', '')
    key = identifier[3:] if re.fullmatch(r'NFS[0-9]{50}', identifier) else ''
    form = _Form(fonts)
    story = list(_header(form, info, dps, key))
    for path, title in [('prest', 'PRESTADOR / FORNECEDOR'), ('toma', 'TOMADOR / ADQUIRENTE'),
                        ('IBSCBS/dest', 'DESTINATÁRIO DA OPERAÇÃO'), ('interm', 'INTERMEDIÁRIO DA OPERAÇÃO')]:
        _party(form, info, dps, path, title)

    form.row(('SERVIÇO PRESTADO', None, 1, True),
             ('Código de Tributação Nacional / Municipal',
              _join(value(dps, 'serv/cServ/cTribNac'), value(dps, 'serv/cServ/cTribMun'))),
             ('Código da NBS', value(dps, 'serv/cServ/cNBS') or ''),
             ('Local da Prestação / Sigla UF / País', _join(_city(value(dps, 'serv/locPrest/cLocPrestacao'), value(info, 'xLocPrestacao')),
                   value(dps, 'serv/locPrest/cPaisPrestacao'))), rule=True)
    classification = value(info, 'xTribMun') or value(info, 'xTribNac')
    if classification:
        form.row(('Classificação do Serviço', classification, 4))
    form.row(('Descrição do Serviço', value(dps, 'serv/cServ/xDescServ') or '', 4), height=111)
    _taxes(form, info, dps)

    extra = [
        f'{label}: {item}' for path, label in [
            ('serv/infoCompl/xInfComp', 'Inf. complementares'), ('subst/chSubstda', 'NFS-e substituída'),
            ('serv/infoCompl/docRef', 'Documento de referência'), ('serv/obra/cObra', 'Código da obra'),
            ('IBSCBS/imovel/inscImobFisc', 'Inscrição imobiliária'), ('serv/atvEvento/idAtvEvt', 'Evento'),
            ('serv/infoCompl/idDocTec', 'Documento técnico'), ('serv/infoCompl/xPed', 'Pedido'),
        ] if (item := value(dps, path))
    ]
    if municipal := value(info, 'xOutInf'):
        extra.append(f'Informações da administração municipal: {municipal}')
    if simple := _percent(value(dps, 'valores/trib/totTrib/pTotTribSN')):
        extra.append(f'Tributos aproximados pelo Simples Nacional: {simple}')
    approximate = {}
    for suffix, label in [('Fed', 'Federais'), ('Est', 'Estaduais'), ('Mun', 'Municipais')]:
        approximate[label] = (_money(value(dps, f'valores/trib/totTrib/vTotTrib/vTotTrib{suffix}')) or
                              _percent(value(dps, f'valores/trib/totTrib/pTotTrib/pTotTrib{suffix}')))
    if any(approximate.values()):
        extra.append('Totais aproximados dos tributos: ' + ', '.join(
            f'{label}: {amount}' for label, amount in approximate.items() if amount))
    form.row(('INFORMAÇÕES COMPLEMENTARES', None, 4, True), rule=True)
    form.row(('', '\n'.join(extra), 4))
    story.append(form.finish())

    def page(canvas, doc):
        canvas.setLineWidth(0.85)
        canvas.rect(2 * mm, 2 * mm, WIDTH - 4 * mm, HEIGHT - 4 * mm)
        canvas.setFont(fonts[0], 6)
        canvas.drawString(MARGIN + 2, 3.5 * mm, 'Representação para conferência · Consulte a situação atual no Portal Nacional.')
        canvas.drawRightString(WIDTH - MARGIN - 2, 3.5 * mm, f'Página {doc.page}')

    output = BytesIO()
    doc = BaseDocTemplate(output, pagesize=A4, title='DANFSe ' + (value(info, 'nNFSe') or ''),
                          initialFontName=fonts[0])
    frame = Frame(MARGIN, 6 * mm, BODY, HEIGHT - 9 * mm,
                  leftPadding=0, rightPadding=0, bottomPadding=0, topPadding=0)
    doc.addPageTemplates(PageTemplate(id='DANFSe', frames=[frame], onPage=page))
    doc.build(story)
    return output.getvalue()
