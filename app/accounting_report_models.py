"""Impressões contábeis baseadas nos campos recuperados, sem paridade visual certificada.

Fontes: docs/referencias/formularios-identificados.csv (CTB020600, CTB020800,
CTB021400, CTB030200, CTB020700/021500/021700). Os formulários comprovam
campos/variantes, não a geometria da saída impressa. Nenhuma assinatura ou
qualificação profissional é inventada por estes modelos.
"""
from collections import OrderedDict
from .report_tables import table_chunks
from decimal import Decimal
from io import BytesIO
import json
from xml.sax.saxutils import escape

from .core import DomainError
from .report_exports import LABELS, REPORT_TITLES, display

NOTICE = 'Baseada nos campos, layout não homologado. Não certifica identidade visual Prosoft.'
GROUPS = {'asset': 'Ativo', 'liability': 'Passivo', 'equity': 'Patrimônio líquido',
          'revenue': 'Receitas', 'expense': 'Despesas'}
LABELS = dict(LABELS, number='Lcto.', journal_ids='Lançamentos de origem',
              account_id='ID da conta', nature='Natureza', report_group='Grupo contábil',
              cost_center_id='ID do centro', cost_center_code='Código do centro',
              assets_cents='Ativo', liabilities_cents='Passivo', equity_cents='Patrimônio líquido',
              unclosed_result_cents='Resultado não encerrado', difference_cents='Diferença',
              account_id_filter='Filtro de conta', cost_center_id_filter='Filtro de centro')
# Frações de largura, em vez de colunas genéricas igualmente espaçadas.
FINANCIAL_KINDS = {'financial', 'cash-flow', 'partners'}
COLUMNS = {
 'financial': [('title_id', .06), ('kind', .09), ('partner_name', .16), ('document', .10), ('due_date', .10), ('amount_cents', .11), ('paid_cents', .11), ('balance_cents', .11), ('status', .10)],
 'cash-flow': [('settlement_id', .08), ('date', .10), ('kind', .10), ('event', .09), ('partner_name', .20), ('document', .13), ('description', .18), ('cash_cents', .12)],
 'partners': [('title_id', .06), ('kind', .09), ('partner_name', .15), ('document', .09), ('due_date', .10), ('amount_cents', .11), ('paid_cents', .11), ('balance_cents', .11), ('status', .10), ('consistent', .08)],
 'bank-movements': [('date', .10), ('bank_account', .18), ('reference', .13), ('description', .35), ('incoming_cents', .12), ('outgoing_cents', .12)],
 'diary': [('date', .10), ('number', .06), ('document', .09), ('classifier', .11),
           ('account_name', .16), ('history', .20), ('debit_cents', .09), ('credit_cents', .09), ('cost_center_name', .10)],
 'consolidated-diary': [('date', .10), ('access_code', .08), ('account_name', .28),
                        ('cost_center_name', .20), ('debit_cents', .12), ('credit_cents', .12), ('journal_ids', .10)],
 'trial-balance': [('access_code', .06), ('classifier', .13), ('account_name', .27),
                   ('opening_cents', .14), ('debit_cents', .13), ('credit_cents', .13), ('closing_cents', .14)],
 'balance-sheet': [('classifier', .16), ('account_name', .32), ('opening_cents', .13),
                   ('debit_cents', .13), ('credit_cents', .13), ('closing_cents', .13)],
 'income-statement': [('classifier', .14), ('account_name', .41), ('debit_cents', .15),
                      ('credit_cents', .15), ('result_cents', .15)],
 'cost-centers': [('access_code', .10), ('account_name', .42), ('debit_cents', .16),
                  ('credit_cents', .16), ('balance_cents', .16)],
}


def validate_first_page(first_page):
    if isinstance(first_page, bool) or not isinstance(first_page, int) or not 1 <= first_page <= 99999:
        raise DomainError('Folha inicial deve ser um inteiro entre 1 e 99999.')


def accounting_pdf(result, first_page=1, show_numbers=False):
    """Renderiza os valores do resultado, sem recalcular ou remover filtros/linhas.

    Campos fora da grade principal ficam no anexo numerado por registro original.
    show_numbers é aceito por compatibilidade; lançamentos são sempre identificados.
    """
    validate_first_page(first_page)
    kind = result['kind']
    if kind == 'trial-balance':
        from .trial_balance_pdf import trial_balance_pdf
        return trial_balance_pdf(result, first_page)
    if kind not in COLUMNS:
        raise DomainError('Modelo contábil indisponível para este relatório.')
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle, PageBreak

    # Match the compact Balancete/Razão type and keep the previous embedded
    # font as a fallback for strings beyond Courier's Windows-1252 repertoire.
    from pathlib import Path
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    fonts = Path(reportlab.__file__).parent / 'fonts'
    if 'AccountingSans' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('AccountingSans', str(fonts / 'Vera.ttf')))
        pdfmetrics.registerFont(TTFont('AccountingSans-Bold', str(fonts / 'VeraBd.ttf')))
    title = REPORT_TITLES[kind]
    out = BytesIO()
    pagesize = landscape(A4)
    width = pagesize[0] - 64 - 12  # ReportLab frame padding (6 pt per side)
    doc = SimpleDocTemplate(out, pagesize=pagesize, leftMargin=32, rightMargin=32,
                           topMargin=72, bottomMargin=42, title=title, author='Escritura Integrada')
    normal = ParagraphStyle('accounting', fontName='Courier', fontSize=7, leading=9, splitLongWords=True)
    bold = ParagraphStyle('accounting-bold', parent=normal, fontName='Courier-Bold')
    heading = ParagraphStyle('section', parent=bold, fontSize=9,
                             leading=12, spaceBefore=8, spaceAfter=4, keepWithNext=True)
    numeric = ParagraphStyle('amount', parent=normal, alignment=2)
    fallback = {style.name: ParagraphStyle(style.name + '-unicode', parent=style,
                fontName='AccountingSans-Bold' if style.fontName == 'Courier-Bold' else 'AccountingSans')
                for style in (normal, bold, heading, numeric)}
    def p(value, style=normal):
        value = str(value if value is not None else '')
        try:
            value.encode('cp1252')
        except UnicodeEncodeError:
            style = fallback[style.name]
        return Paragraph(escape(value).replace('\n', '<br/>'), style)
    def val(key, value):
        if value is None:
            return ''
        if key.endswith('_cents'):
            amount = Decimal(value) / 100
            text = f'{abs(amount):,.2f}'.replace(',', '@').replace('.', ',').replace('@', '.')
            if kind not in FINANCIAL_KINDS and key in {'opening_cents', 'closing_cents', 'balance_cents'}:
                return text + (' C' if amount < 0 else ' D')
            return ('-' if amount < 0 else '') + text
        if key == 'report_group':
            return GROUPS.get(value, value)
        if key == 'date' or key.endswith('_date'):
            return '/'.join(str(value).split('-')[::-1])
        return display(key, value)
    def table(data, widths, header=True):
        t = LongTable(data, colWidths=widths, repeatRows=1 if header else 0,
                      hAlign='LEFT', splitByRow=1, splitInRow=1)
        commands = [('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('TOPPADDING', (0, 0), (-1, -1), 2)]
        if header:
            commands.extend([('LINEABOVE', (0, 0), (-1, 0), .5, colors.black),
                             ('LINEBELOW', (0, 0), (-1, 0), .5, colors.black)])
        t.setStyle(TableStyle(commands))
        return t

    def add_chunks(story, data, widths):
        for index, chunk in enumerate(table_chunks(data)):
            if index:
                # New internal table => new sheet; do not print its repeated
                # column header again halfway down the previous sheet.
                story.append(PageBreak())
            story.append(table(chunk, widths))

    filters = dict(result.get('filters') or {})
    for key in ('account_id', 'cost_center_id'):
        if result.get(key) is not None:
            filters.setdefault(key, result[key])
    story = [p(result.get('company_name', ''), heading),
             p('Empresa: ' + str(result.get('company_code', '')) + ' | CNPJ: ' + str(result.get('company_tax_id', ''))),
             p('Período: ' + val('date', result['start']) + ' a ' + val('date', result['end'])),
             p(NOTICE), p(result.get('scope_note', '')),
             p('Filtros: ' + ('; '.join({'account_ids':'Contas (IDs)','account_selection':'Contas selecionadas','account_id':'Conta','cost_center_id':'Centro de custo','query':'Pesquisa','direction':'Operação','status':'Situação'}.get(key,LABELS.get(key,key.replace('_',' ').capitalize()))+': '+str(display(key,value)) for key,value in filters.items() if value not in (None,'',[],{})) or 'Sem filtros adicionais.')),
             p('Valores em reais. Entradas e saídas bancárias; movimento líquido não representa saldo.' if kind=='bank-movements' else 'Valores em reais. Saldos e baixas atuais dos títulos; não são saldos contábeis históricos.' if kind in {'financial','partners'} else 'Valores em reais. Entradas positivas, saídas negativas; estornos invertem o sinal da baixa.' if kind=='cash-flow' else 'Valores em reais. Saldos: D = devedor; C = credor. Resultado positivo = lucro; negativo = prejuízo.'), Spacer(1, 8)]
    rows = result.get('rows', [])
    sections = OrderedDict()
    for index, row in enumerate(rows, 1):
        if kind in {'balance-sheet', 'income-statement'}:
            key = row.get('report_group') or 'Sem classificação'
            name = GROUPS.get(key, key)
        elif kind == 'cost-centers':
            # Homônimos não devem fundir centros distintos.
            key = (row.get('cost_center_id'), row.get('cost_center_code'), row.get('cost_center_name'))
            code = row.get('cost_center_code')
            name = 'Centro de custo: ' + (str(code) + ' - ' if code else '') + str(row.get('cost_center_name') or 'Sem centro')
            if row.get('cost_center_id') is not None:
                name += ' | ID ' + str(row['cost_center_id'])
        else:
            key, name = '', ''
        sections.setdefault(key, (name, []))[1].append((index, row))
    columns = COLUMNS[kind]
    keys = [key for key, _ in columns]
    # Registro original estável permite conferir anexo mesmo com agrupamento.
    widths = [width * .04] + [width * .96 * weight / sum(w for _, w in columns) for _, weight in columns]
    # Keep each monetary value intact on one line. Reallocate space from
    # other columns when a larger balance needs more than its usual share.
    minimum = [widths[0]]
    for key, col_width in zip(keys, widths[1:]):
        if key.endswith('_cents'):
            longest = max((pdfmetrics.stringWidth(val(key, row.get(key)), 'Courier', normal.fontSize)
                           for row in rows), default=0)
            minimum.append(max(min(30, col_width), longest + 5))
        elif key == 'date' or key.endswith('_date'):
            minimum.append(max(min(30, col_width), pdfmetrics.stringWidth('31/12/2026', 'Courier', normal.fontSize) + 5))
        else:
            minimum.append(min(30, col_width))
    needed = sum(max(0, low - nominal) for nominal, low in zip(widths, minimum))
    spare = sum(max(0, nominal - low) for nominal, low in zip(widths, minimum))
    if needed:
        if needed > spare:
            raise DomainError('Valores excedem a largura do relatório. Confira os dados ou exporte em planilha.')
        widths = [max(low, nominal) - needed * max(0, nominal - low) / spare
                  for nominal, low in zip(widths, minimum)]
    for name, records in sections.values():
        if name:
            story.append(p(name, heading))
        data = [[p('Reg.', bold)] + [p(LABELS.get(key, key), bold) for key in keys]]
        for index, row in records:
            def cell(key):
                value = row.get(key)
                if kind == 'consolidated-diary' and key == 'cost_center_name' and row.get('cost_center_code'):
                    value = ' - '.join(str(part) for part in (row['cost_center_code'], value) if part)
                return p(val(key, value), numeric if key.endswith('_cents') else normal)
            data.append([p(index)] + [cell(key) for key in keys])
        add_chunks(story, data, widths)
    if not rows:
        story.append(p('Nenhum registro nos filtros selecionados.'))
    story.append(p('Totais do escopo consultado', heading))
    totals = result.get('totals', {})
    if totals:
        story.append(table([[p('Descrição', bold), p('Valor', bold)]] + [[p(LABELS.get(key, key)), p(val(key, value), numeric)]
                           for key, value in totals.items()], [width * .72, width * .28]))
    else:
        story.append(p('Sem totalizadores fornecidos.'))

    extras = [(index, [(key, value) for key, value in row.items() if key not in keys]) for index, row in enumerate(rows, 1)]
    extras = [(index, values) for index, values in extras if values]
    if extras:
        story += [PageBreak(), p('Anexo de conferência - campos complementares', heading),
                  p('Reg. corresponde ao registro da grade principal; nenhum campo do resultado foi omitido.')]
        data = [[p('Reg.', bold), p('Campo', bold), p('Valor', bold)]]
        for index, fields in extras:
            for key, value in fields:
                data.append([p(index), p(LABELS.get(key, key)), p(val(key, value))])
        add_chunks(story, data, [width * .06, width * .25, width * .69])

    def header_footer(canvas, document):
        page = first_page + document.page - 1
        if page > 99999:
            raise DomainError('Paginação excede a folha 99999. Reduza a folha inicial ou o escopo.')
        canvas.saveState()
        canvas.setFont('Courier-Bold', 9)
        canvas.drawString(32, pagesize[1] - 32, title.upper())
        canvas.setFont('Courier', 7)
        canvas.drawRightString(pagesize[0] - 32, pagesize[1] - 32, f'Folha: {page:05d}')
        heading_line = 'Continuação' if document.page > 1 else ('Escritura Integrada - relatório financeiro' if kind in FINANCIAL_KINDS else 'Escritura Integrada - impressão contábil')
        prefix = heading_line + ' | Empresa: '
        suffix = ' | CNPJ/CPF: ' + str(result.get('company_tax_id', ''))
        code = ' '.join(str(result.get('company_code', '')).split())
        font = 'Courier'
        try:
            code.encode('cp1252')
        except UnicodeEncodeError:
            font = 'AccountingSans'
        # Keep the fiscal identity visible even for a long internal code;
        # the first page contains the complete code in the wrapped metadata.
        budget = pagesize[0] - 64 - pdfmetrics.stringWidth(prefix + suffix, font, 7)
        if pdfmetrics.stringWidth(code, font, 7) > budget:
            while code and pdfmetrics.stringWidth(code + '...', font, 7) > budget:
                code = code[:-1]
            code += '...'
        canvas.setFont(font, 7)
        canvas.drawString(32, pagesize[1] - 49, prefix + code + suffix)
        canvas.line(32, pagesize[1] - 57, pagesize[0] - 32, pagesize[1] - 57)
        canvas.setFont('Courier', 6)
        canvas.drawString(32, 24, 'Baseada nos campos, layout não homologado | ' + val('date', result['start']) + ' a ' + val('date', result['end']))
        canvas.drawRightString(pagesize[0] - 32, 24, f'Página {document.page}')
        canvas.restoreState()
    doc.build(story, onFirstPage=header_footer, onLaterPages=header_footer)
    return out.getvalue(), 'application/pdf'
