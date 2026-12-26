"""Exercise the two capture screens using only the local demo and synthetic references."""
from io import BytesIO
from zipfile import ZipFile

from playwright.sync_api import expect


def run(page, url, cid, nav, check, shot):
    session=page.request.get(url+'/api/session').json()
    unit=next(c['tax_id'] for c in page.request.get(url+'/api/companies').json() if c['id']==cid)
    # No provider is contacted. The demo's NF-Stock and CBS schedulers are disabled.
    root=f'/api/companies/{cid}/integrations/nfstock'
    configured=page.request.post(url+root+'/settings',headers={'X-CSRF-Token':session['csrf_token']},
        data={'crm':'42','token':'synthetic-browser-token','targets':[unit],'interval_minutes':0})
    assert configured.ok, configured.text()
    nav('NF-Stock')
    mode=page.get_by_role('combobox',name='Sincronizar',exact=True)
    expect(mode).to_have_value('full')
    expect(page.get_by_text('O NF-Stock limita esse endpoint aos últimos 90 dias.',exact=False)).to_be_visible()
    page.get_by_role('button',name='Reconsultar lote recente').click()
    expect(page.get_by_text('Sincronização solicitada para os estabelecimentos vinculados.',exact=False)).to_be_visible()
    page.get_by_role('button',name='Ver XMLs recebidos').click()
    expect(page.get_by_role('heading',name='XMLs recebidos da empresa')).to_be_visible()
    page.get_by_role('tab',name='Sincronização',exact=True).click()
    mode.select_option('dates')
    page.get_by_label('Data inicial').fill('2025-01-01')
    page.get_by_label('Data final').fill('2026-12-31')
    page.get_by_role('button',name='Sincronizar intervalo').click()
    expect(page.get_by_text('Período de emissão · 2025-01-01 a 2026-12-31')).to_be_visible()
    page.get_by_role('button',name='Cancelar busca').click()
    expect(page.get_by_role('button',name='Cancelar busca')).to_have_count(0)
    mode.select_option('nsu')
    page.get_by_label('NSU inicial').fill('9007199254740993')
    page.get_by_label('NSU final').fill('9007199254740994')
    page.get_by_role('button',name='Sincronizar intervalo').click()
    expect(page.get_by_text('Intervalo de NSU · 9007199254740993 a 9007199254740994')).to_be_visible()
    shot('nfstock-intervalos.png')
    # Demo workers are off. Present a finished run and exercise the browser's native download.
    archives_url='**/integrations/nfstock/ranges/archives?*'
    file_url='**/integrations/nfstock/ranges/fixture-zip/originals.zip'
    block=BytesIO()
    with ZipFile(block,'w') as package:
        package.writestr('nota.xml','<teste/>')
    page.route(archives_url,lambda route:route.fulfill(json={'more':False,'rows':[{
        'id':'fixture-zip','target':unit,'mode':'dates','start':'2025-01-01','end':'2026-12-31',
        'archive_count':1,'updated':'2026-11-20T12:00:00Z'}]}))
    page.route(file_url,lambda route:route.fulfill(body=block.getvalue(),content_type='application/zip',
        headers={'Content-Disposition':'attachment; filename="nfstock-periodo.zip"'}))
    try:
        page.get_by_role('tab',name='Histórico',exact=True).click()
        with page.expect_download() as downloading:
            page.get_by_role('link',name='Baixar ZIP',exact=True).click()
        download=downloading.value
        assert download.suggested_filename=='nfstock-periodo.zip'
        with ZipFile(download.path()) as z:
            assert z.read('nota.xml')==b'<teste/>'
    finally:
        page.unroute(archives_url)
        page.unroute(file_url)
    nav('NFC-e BA / SVRS')
    period=session['period']
    base='29'+period[2:4]+period[5:7]+unit+'65001'+'0'*17+'1'
    rem=sum((ord(c)-48)*(i%8+2) for i,c in enumerate(reversed(base)))%11
    key=base+str(11-rem if rem>1 else 0)
    page.get_by_role('button',name='Digitar chaves').click()
    modal=page.get_by_role('dialog')
    modal.get_by_label('Chaves de acesso').fill(key)
    modal.get_by_role('button',name='Adicionar à fila').click()
    expect(page.get_by_text(key,exact=True)).to_be_visible()
    page.get_by_role('button',name='Importar TXT').click()
    modal.get_by_label('Arquivo TXT').set_input_files({'name':'fixture.txt','mimeType':'text/plain','buffer':(key+'\nINVALIDA').encode()})
    modal.get_by_role('button',name='Adicionar à fila').click()
    expect(modal.get_by_text('Linha 2',exact=False)).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.get_by_text(key,exact=True)).to_have_count(1)
    page.get_by_role('button',name='Obter pelo Monitor',exact=True).click()
    expect(modal.get_by_role('heading',name='Obter NFC-e pelo Monitor')).to_be_visible()
    expect(modal.get_by_role('button',name='Iniciar coleta')).to_be_disabled()
    expect(modal.get_by_text('Nenhum Monitor vinculado à empresa.')).to_be_visible()
    shot('nfce-ba-monitor-indisponivel.png')
    page.keyboard.press('Escape')
    expect(modal).to_have_count(0)
    check('NFC-e BA: diálogo da coleta, bloqueio sem instalação e fechamento por Escape.')
    # Check the real action's payload without opening a fiscal request.
    sent=[]
    def intercept(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={'id':999})
    def status(route):
        route.fulfill(json={'last':{'id':999,'state':'fila','created':'2026-11-20T12:00:00Z','detail':''}})
    page.route('**/fiscal-sources/svrs/receita',status)
    page.route('**/assisted/requests',intercept)
    page.get_by_role('button',name='Buscar na Receita').click()
    expect(page.get_by_text('Consulta de débitos CBS nº 999',exact=False)).to_be_visible()
    page.unroute('**/assisted/requests',intercept)
    assert sent==[{'env':'beta-producao','kind':'debito'}]
    shot('nfce-ba-fila-desktop.png')
    viewport=page.viewport_size
    try:
        page.set_viewport_size({'width':390,'height':844})
        expect(page.get_by_role('heading',name='Fila de NFC-e')).to_be_visible()
        assert page.locator('main').evaluate('el => el.scrollWidth <= el.clientWidth+1')
        shot('nfce-ba-fila-celular.png')
    finally:
        page.set_viewport_size(viewport)
        page.unroute('**/fiscal-sources/svrs/receita',status)
    check('NF-Stock por período e NSU. NFC-e BA por digitação, TXT e consulta CBS simulada, em desktop e celular.')
