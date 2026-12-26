"""Native origin selection over ERP and Monitor receipts."""
from io import BytesIO
import json
import os
from pathlib import Path
import threading
import time
import zipfile

import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_erp_documental_intake import DocumentalTests
from app import intake

out=Path(os.environ.get('ESCRITURA_SOURCE_BROWSER_ARTIFACTS','artifacts/erp-documental'))
out.mkdir(parents=True,exist_ok=True)
case=DocumentalTests('test_documental_default_mixed_xml_sped_txt_and_independent_receipts')
case.setUp(); server=None
try:
    path,h=case.erp()
    raw=case.fixture()
    z=BytesIO()
    with zipfile.ZipFile(z,'w') as archive:
        archive.writestr('producao.xml',raw.replace(b'<tpAmb>2',b'<tpAmb>1'))
        archive.writestr('teste.xml',raw)
    response=case.upload(path,h,z.getvalue(),'erp-demonstracao.zip')
    assert response.status_code==202,response.text
    key=response.json()['protocol']
    monitor=case.client.post(case.scope('/integrations/monitor'),json={'name':'Estação fictícia'}).json()
    other=case.client.post('/integrations/v1/monitor/files',headers={'Authorization':'Bearer '+monitor['token']},
                           params={'filename':'monitor-demonstracao.xml'},content=raw.replace(b'<tpAmb>2',b'<tpAmb>1'))
    assert other.status_code==202,other.text
    while intake.process(case.core.db):pass
    server=uvicorn.Server(uvicorn.Config(case.app,host='127.0.0.1',port=0,log_level='error',lifespan='off'))
    worker=threading.Thread(target=server.run,daemon=True);worker.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.1)
    else:raise RuntimeError('Servidor sintético indisponível.')
    url=f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
        context=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
        context.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=url)])
        page=context.new_page();page.set_default_timeout(12000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role('navigation',name='Navegação principal')
        expect(nav).to_be_visible()
        button=nav.locator('button[data-view=assisted]')
        expect(button).to_be_attached()
        if not button.is_visible():button.locator('xpath=ancestor::details').locator('summary').click()
        expect(button).to_be_visible();button.click()
        expect(page.get_by_label('Ambiente',exact=True)).to_be_visible()
        page.get_by_label('Ambiente',exact=True).select_option('piloto-producao-restrita')
        page.get_by_role('tab',name='Integrações',exact=True).click()
        queue=page.get_by_label('Fila de recepção')
        expect(queue).to_have_value('context')
        queue.select_option('documental')
        origin=page.get_by_label('Origem da recepção',exact=True)
        origin.select_option('Agente')
        expect(page.get_by_role('button',name='monitor-demonstracao.xml',exact=False)).to_be_visible()
        expect(page.get_by_role('button',name='erp-demonstracao.zip',exact=False)).to_have_count(0)
        page.screenshot(path=str(out/'fila-monitor.png'),animations='disabled')
        origin.select_option('ERP')
        expect(page.get_by_role('button',name='erp-demonstracao.zip',exact=False)).to_be_visible()
        expect(page.get_by_role('button',name='monitor-demonstracao.xml',exact=False)).to_have_count(0)
        page.get_by_role('button',name='erp-demonstracao.zip',exact=False).click()
        expect(page.get_by_text('Protocolo '+key,exact=True)).to_be_visible()
        production=page.get_by_role('checkbox',name='producao.xml')
        pilot=page.get_by_role('checkbox',name='teste.xml')
        expect(production).to_be_enabled()
        expect(pilot).to_be_disabled()
        expect(page.get_by_text('XML de teste: preservado para consulta, sem escrituração.',exact=True)).to_be_visible()
        production.check()
        page.screenshot(path=str(out/'fila-documental.png'),animations='disabled')
        page.get_by_role('button',name='Preparar prévia',exact=True).click()
        expect(page.get_by_text('Confira o lote em Importações fiscais.',exact=False)).to_be_visible()
        page.screenshot(path=str(out/'previa-erp.png'),animations='disabled')
        page.get_by_role('tabpanel',name='Apuração assistida').get_by_role('button',name='Importações fiscais',exact=True).click()
        choose=page.get_by_label('Origem da importação')
        expect(choose).to_be_visible()
        for origin,label in [('erp','ERP / API'),('agent','Monitor / Agente')]:
            choose.select_option(origin)
            expect(page.get_by_role('heading',name=label,exact=True)).to_be_visible()
            expect(page.get_by_role('cell',name='XML disponível',exact=True)).to_have_count(1)
            page.screenshot(path=str(out / ('importacao-'+origin+'.png')),animations='disabled')
        assert not errors,errors
        browser.close()
    assert case.core.documents(case.a['id'],'2026-11')==[]
    receipt=case.client.get(path+'/'+key,headers=h).json()
    assert receipt['files'][0]['preparation_allowed'] and not receipt['files'][1]['preparation_allowed']
    # No token, raw bytes or live data in the saved evidence.
    (out/'recibo-sintetico.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False))
    print('Chromium: lotes de ERP e Monitor filtrados separadamente; mesmo XML aparece em ambas as origens, uma vez em cada; prévia sem escrituração.')
finally:
    if server:server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
