"""Livros de serviços no padrão tipográfico do balancete, com totais por coluna."""
from html import escape
from io import BytesIO
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, LongTable, Paragraph, TableStyle
from .report_exports import display

LABELS={'document':'Nota','partner_name':'Contraparte','date':'Data','movimento':'Movimento',
        'base_cents':'Base ISS','total_cents':'Valor contábil','iss_cents':'ISS','iss_withheld_cents':'ISS retido',
        'inss_cents':'INSS','irrf_cents':'IRRF','csll_cents':'CSLL','pis_cents':'PIS','cofins_cents':'Cofins',
        'referencia_cents':'Fiscal líquido de descontos','contabil_cents':'Contábil','diferenca_cents':'Diferença',
        'lancamento':'Lançamento','pendencia':'Pendência','municipio':'Município','estabelecimento':'Estabelecimento'}
BASE=['document','partner_name','date','movimento']
FIELDS={'provided':BASE+['total_cents','base_cents','iss_cents','iss_withheld_cents'],
        'taken':BASE+['total_cents','base_cents','iss_cents','iss_withheld_cents'],
        'retentions':['document','partner_name','iss_withheld_cents','inss_cents','irrf_cents','csll_cents','pis_cents','cofins_cents'],
        'reconciliation':BASE+['referencia_cents','contabil_cents','diferenca_cents','lancamento'],
        'pending':['document','partner_name','estabelecimento','pendencia']}

def render(data,kind):
    buf=BytesIO()
    width,height=landscape(A4)
    doc=SimpleDocTemplate(buf,pagesize=(width,height),leftMargin=26,rightMargin=26,topMargin=72,bottomMargin=30,title=data['title'])
    style=ParagraphStyle('servicos',fontName='Courier',fontSize=8,leading=10)
    head=ParagraphStyle('servicos-cabecalho',parent=style,fontName='Courier-Bold')
    def cell(value,bold=False): return Paragraph(escape(str(value)),head if bold else style)
    keys=FIELDS[kind]
    weights=[2.7 if k in ('partner_name','pendencia') else 1.3 if k=='estabelecimento' else 1 for k in keys]
    widths=[doc.width*w/sum(weights) for w in weights]
    headers=[cell(LABELS[k],True) for k in keys]
    rows=[[cell(display(k,row.get(k))) for k in keys] for row in data['rows']]
    if rows:
        rows.append([cell('Total',True) if i==0 else cell(display(k,data['totals'].get(k)),True) if k.endswith('_cents') else ''
                     for i,k in enumerate(keys)])
    story=[]
    for offset in range(0,len(rows),200):
        table=LongTable([headers]+rows[offset:offset+200],colWidths=widths,repeatRows=1)
        table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LINEABOVE',(0,0),(-1,0),.5,'black'),
            ('LINEBELOW',(0,0),(-1,0),.5,'black'),('LEFTPADDING',(0,0),(-1,-1),2),('RIGHTPADDING',(0,0),(-1,-1),2)]))
        story.append(table)
    if not rows: story.append(cell('Nenhum registro nos filtros selecionados.'))
    story.append(cell(data['scope_note']))
    def page(canvas,document):
        canvas.saveState();canvas.setFont('Courier-Bold',12)
        canvas.drawString(26,height-26,data['title']);canvas.setFont('Courier',9)
        canvas.drawString(26,height-40,data['company_name'][:90])
        canvas.drawString(26,height-54,data['start']+' a '+data['end'])
        canvas.drawRightString(width-26,height-40,'Folha '+str(document.page))
        canvas.restoreState()
    doc.build(story,onFirstPage=page,onLaterPages=page)
    return buf.getvalue(),'application/pdf'
