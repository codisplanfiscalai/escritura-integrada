"""Local Chromium: F8, auditor history and item evidence. Synthetic data only."""
import os
from pathlib import Path
import threading
import time
import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_capital_reduction_audit import CapitalAuditHTTP, xml

out=Path(os.environ['ESCRITURA_CAPITAL_ARTIFACTS'])
case=CapitalAuditHTTP('test_audit_pdf_excel_snapshot_no_posts')
case.setUp()
server=None
try:
    case.core.create_exercise(case.a['id'],{'module':'fiscal','year':2027,'reason':'Exercício sintético'},'Teste')
    case.activate(case.a['id'],'2027-03')
    job=case.submit(xml(case.a['tax_id']),start='2027-03-01',end='2027-03-31',key='capital-browser',name='Redução sintética')
    assert job['status']=='completed',job['error']
    server=uvicorn.Server(uvicorn.Config(case.app,host='127.0.0.1',port=0,log_level='error',lifespan='off'))
    worker=threading.Thread(target=server.run,daemon=True);worker.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.1)
    else:raise RuntimeError('Servidor indisponível.')
    url=f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
        ctx=browser.new_context(viewport={'width':1440,'height':1000},locale='pt-BR')
        ctx.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=url)])
        page=ctx.new_page();page.set_default_timeout(15000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role('navigation',name='Navegação principal')
        expect(nav).to_be_visible()
        page.keyboard.press('F8')
        dialog=page.get_by_role('dialog')
        dialog.get_by_label('Empresa',exact=True).select_option(str(case.a['id']))
        dialog.get_by_label('Ano a fixar (opcional)').fill('2027')
        dialog.get_by_label('Competência a fixar (opcional)').select_option('03')
        dialog.get_by_role('button',name='Aplicar contexto').click()
        expect(dialog).to_have_count(0)
        button=nav.locator('button[data-view=auditor]')
        expect(button).to_be_attached()
        if not button.is_visible():button.locator('xpath=ancestor::details').locator('summary').click()
        expect(button).to_be_visible();button.click()
        page.locator('.history-table tr').filter(has_text='Redução sintética').get_by_role('button',name='Abrir').click()
        page.locator('.auditor-tabs').get_by_role('button',name='Documentos',exact=True).click()
        page.get_by_role('button',name='Inspecionar documento 1').click()
        dialog.get_by_role('button',name='Auditoria e memória').click()
        dialog.locator('summary').filter(has_text='Item 1 ·').click()
        expect(dialog.get_by_text('Reduções de IBS e CBS são independentes.',exact=False)).to_be_visible()
        row=dialog.get_by_role('row',name='IBS 110.000,00 Não informado 110.000,00',exact=True)
        expect(row).to_contain_text('110.000,00')
        expect(dialog.get_by_role('row').filter(has_text='90.000,00')).to_contain_text('20.000,00')
        expect(dialog.get_by_role('row',name='CBS 2.080,00 2.080,00 0,00',exact=True)).to_be_visible()
        expect(dialog.get_by_text('Não recalculado',exact=True).first).to_be_visible()
        dialog.get_by_text('Bem móvel usado e redução de base',exact=True).scroll_into_view_if_needed()
        page.screenshot(path=str(out/'reducao-bases.png'),animations='disabled')
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        assert not errors,errors
        assert case.core.documents(case.a['id'])==[]
        browser.close()
    print('Chromium: auditoria 03/2027 via F8 e inspeção; IBS 110.000,00 sem redução informada, CBS 20.000,00 após redução declarada, sem escrituração.')
finally:
    if server:server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
