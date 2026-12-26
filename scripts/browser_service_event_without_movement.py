"""Browser acceptance with one synthetic cancellation, no fiscal transmission."""
import os
import threading
import time
from pathlib import Path
from test_service_event_without_movement import ServiceNoMovementTests
from test_service_register_postgres import note,event
import uvicorn
from playwright.sync_api import expect,sync_playwright

output=Path(os.environ.get('ESCRITURA_SERVICE_EVENT_BROWSER_ARTIFACTS','artifacts/service-event'))
output.mkdir(parents=True,exist_ok=True)
case=ServiceNoMovementTests('test_cancelled_received_without_document_is_registered_once_without_profile_or_movement')
case.setUp()
server=None
try:
    case.upload(note(93),'original.xml');case.upload(event(93),'cancelamento.xml')
    server=uvicorn.Server(uvicorn.Config(case.app,host='127.0.0.1',port=0,log_level='error',lifespan='off'))
    worker=threading.Thread(target=server.run,daemon=True);worker.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.1)
    else:raise RuntimeError('Servidor sintético indisponível.')
    url=f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
        context=browser.new_context(viewport={'width':1550,'height':1060},locale='pt-BR')
        context.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=url)])
        page=context.new_page();page.set_default_timeout(10000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        button=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name='Escrituração e documentos',exact=True,include_hidden=True)
        group=button.locator('xpath=ancestor::details')
        if group.count() and group.first.get_attribute('open') is None:group.first.locator('summary').first.click()
        button.click()
        page.get_by_role('tab',name='Serviços prestados',exact=True).click()
        panel=page.locator('.service-books')
        panel.get_by_label('Exibir').select_option('reception')
        expect(panel.get_by_role('button',name='Registrar evento',exact=True)).to_have_count(1)
        expect(panel.get_by_role('button',name='Escriturar',exact=True)).to_have_count(0)
        panel.get_by_role('button',name='Registrar evento',exact=True).click()
        dlg=page.get_by_role('dialog',name='Consultar NFS-e · 93',exact=True)
        expect(dlg.get_by_text('Evento antes da escrituração',exact=True)).to_be_visible()
        expect(dlg.get_by_role('link',name='XML do evento',exact=True)).to_be_visible()
        confirm=dlg.get_by_role('button',name='Registrar sem movimento',exact=True)
        expect(confirm).to_be_disabled()
        dlg.get_by_label('Justificativa da revisão').fill('Conferência do evento sintético')
        # A data é informada no formato da UI, não inferida do cancelamento.
        dlg.get_by_label('Data do registro').fill('15/11/2026')
        expect(confirm).to_be_enabled()
        confirm.scroll_into_view_if_needed()
        page.screenshot(path=str(output/'confirmacao.png'),animations='disabled')
        confirm.click()
        expect(dlg).to_have_count(0)
        expect(panel.get_by_text('Escriturada sem movimento',exact=True)).to_be_visible()
        expect(panel.get_by_role('button',name='Registrar evento',exact=True)).to_have_count(0)
        page.screenshot(path=str(output/'resultado.png'),animations='disabled')
        doc=case.core.documents(case.a['id'])[0]
        assert doc['total_cents']==10000 and doc['service_event_without_movement']['no_movement']
        assert case.report('provided')['totals']['total_cents']==0
        assert case.core.titles(case.a['id'])==[] and case.core.journals(case.a['id'])==[]
        assert not errors,errors
        browser.close()
        print('Chromium: registro sem movimento concluído, XML original R$100, livro R$0, sem título ou lançamento.')
finally:
    if server:
        server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
