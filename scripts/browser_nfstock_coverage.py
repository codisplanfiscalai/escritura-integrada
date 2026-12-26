"""Local browser acceptance for recent versus historical NF-Stock collection."""
import os
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_nfstock import NFStockTests

output = Path(os.environ.get('ESCRITURA_NFSTOCK_BROWSER_ARTIFACTS','artifacts/nfstock-coverage'))
output.mkdir(parents=True,exist_ok=True)
case = NFStockTests('test_novidades_rejects_confirmed_nsu_and_restarts_without_skipping')
case.setUp()
server = None
try:
    # Establish a real local checkpoint without contacting Alterdata.
    case.responses.append(case.page(1,1,1,7))
    assert case.sync.collect(case.cid,case.uid,case.target)['state']=='completed'
    server = uvicorn.Server(uvicorn.Config(case.app,host='127.0.0.1',port=0,log_level='error',lifespan='off'))
    worker = threading.Thread(target=server.run,daemon=True);worker.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.1)
    else:raise RuntimeError('Servidor sintético indisponível.')
    url = f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True,executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
        context = browser.new_context(viewport={'width':1440,'height':950},locale='pt-BR')
        context.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=url)])
        page = context.new_page();page.set_default_timeout(10000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role('navigation',name='Navegação principal')
        expect(nav).to_be_visible()
        button=nav.get_by_role('button',name='NF-Stock',exact=True,include_hidden=True)
        expect(button).to_be_attached()
        if not button.is_visible():nav.locator('summary[data-group=integrations]').click()
        expect(button).to_be_visible()
        button.click()
        mode = page.get_by_role('combobox',name='Sincronizar',exact=True)
        expect(mode).to_have_value('full')
        expect(page.get_by_text('O NF-Stock limita esse endpoint aos últimos 90 dias.',exact=False)).to_be_visible()
        expect(page.get_by_role('button',name='Reconsultar lote recente')).to_be_visible()
        page.screenshot(path=str(output/'lote-recente.png'),animations='disabled')
        mode.select_option('incremental')
        expect(page.get_by_text('A API de novidades tem cobertura de até 90 dias.',exact=False)).to_be_visible()
        expect(page.get_by_text('Último NSU confirmado',exact=True).locator('..')).to_contain_text('7')
        mode.select_option('dates')
        page.get_by_label('Data inicial').fill('2024-01-01')
        page.get_by_label('Data final').fill('2026-12-31')
        page.get_by_role('button',name='Sincronizar intervalo').click()
        expect(page.get_by_text('Período de emissão · 2024-01-01 a 2026-12-31')).to_be_visible()
        expect(page.get_by_text('A busca por datas aceita vários exercícios.',exact=False)).to_be_visible()
        page.screenshot(path=str(output/'periodo-historico.png'),animations='disabled')
        assert case.cursor()==7
        page.get_by_role('button',name='Cancelar busca').click()
        expect(page.get_by_role('button',name='Cancelar busca')).to_have_count(0)
        assert case.cursor()==7 and not errors,errors
        browser.close()
        print('Chromium: lote recente identificado, histórico de três exercícios solicitado/cancelado sem alterar NSU 7.')
finally:
    if server:
        server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
