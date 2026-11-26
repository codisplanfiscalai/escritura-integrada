"""Capture the running Vue application using synthetic records in a disposable PostgreSQL schema."""
import os
import sys
import threading
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT)]
from test_service_register_postgres import DSN, ServiceRegisterTests, note

def main():
    import uvicorn
    from playwright.sync_api import expect, sync_playwright
    if not DSN: raise SystemExit('Defina ESCRITURA_POSTGRES_TEST_DSN para uma base descartável de testes.')
    case=ServiceRegisterTests('test_directions_withholding_reports_and_balanced_accruals')
    output=ROOT/'docs/evidence/servicos';output.mkdir(parents=True,exist_ok=True)
    case.setUp()
    server=None
    try:
        for direction in ('outgoing','incoming'): case.configure(direction)
        for n,incoming,ret in ((101,False,True),(102,False,False),(203,True,True),(204,True,False)):
            case.upload(note(n,incoming,ret),f'servico-{n}.xml')
        case.confirm(case.rows());ids=[r['document_id'] for r in case.rows()]
        case.integrate(ids)
        case.upload(note(105),'a-conferir-105.xml')
        server=uvicorn.Server(uvicorn.Config(case.app,host='127.0.0.1',port=0,log_level='error',lifespan='off'))
        worker=threading.Thread(target=server.run,daemon=True);worker.start()
        for _ in range(120):
            if server.started: break
            time.sleep(.1)
        port=server.servers[0].sockets[0].getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,**({'executable_path':os.environ['ESCRITURA_TEST_BROWSER']} if os.getenv('ESCRITURA_TEST_BROWSER') else {}))
            context=browser.new_context(viewport=dict(width=1550,height=1060),locale='pt-BR')
            context.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=base)])
            page=context.new_page();page.set_default_timeout(10000)
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            def nav(name):
                button=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name=name,exact=True,include_hidden=True)
                details=button.locator('xpath=ancestor::details')
                if details.count() and details.first.get_attribute('open') is None: details.first.locator('summary').first.click()
                button.click()
            page.goto(base);nav('Escrituração e documentos')
            page.get_by_role('tab',name='Serviços prestados',exact=True).click()
            expect(page.get_by_role('heading',name='Documentos fiscais')).to_be_visible()
            expect(page.get_by_role('button',name='Consultar',exact=True)).to_have_count(2)
            page.screenshot(path=str(output/'prestados.png'))
            page.get_by_role('tab',name='Serviços tomados',exact=True).click()
            expect(page.get_by_role('button',name='Consultar',exact=True)).to_have_count(2)
            page.screenshot(path=str(output/'tomados.png'))
            page.get_by_role('button',name='Consultar',exact=True).first.click()
            page.get_by_role('tab',name='Origem e histórico',exact=True).click()
            expect(page.get_by_role('heading',name='Origens e eventos')).to_be_visible()
            page.screenshot(path=str(output/'conferencia-xml.png'))
            page.keyboard.press('Escape')
            page.get_by_text('Relatórios de serviços',exact=True).click()
            page.get_by_label('Relatório',exact=True).select_option('reconciliation')
            page.get_by_role('button',name='Conferir relatório').click()
            expect(page.get_by_role('heading',name='Conferência fiscal × contábil')).to_be_visible()
            page.get_by_role('heading',name='Conferência fiscal × contábil').scroll_into_view_if_needed()
            page.screenshot(path=str(output/'fiscal-contabil.png'))
            browser.close()
            if errors: raise AssertionError(errors)
        print('Quatro capturas produzidas na interface Vue com API autenticada e PostgreSQL.')
    finally:
        if server:
            server.should_exit=True;worker.join(timeout=4)
        case.tearDown();case.doCleanups()

if __name__=='__main__':main()
