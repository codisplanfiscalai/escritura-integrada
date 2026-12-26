"""Exercise global IE editing, F8 company switch and local snapshot through real UI."""
import os
from pathlib import Path
import threading
import time

import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_core import CoreApiTests

out=Path(os.environ.get('ESCRITURA_IE_ARTIFACTS','artifacts/shared-ie'))
out.mkdir(parents=True,exist_ok=True)
case=CoreApiTests('test_company_scope') if hasattr(CoreApiTests,'test_company_scope') else CoreApiTests(next(x for x in dir(CoreApiTests) if x.startswith('test_')))
case.setUp()
server=None
try:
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
        errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role('navigation',name='Navegação principal')
        expect(nav).to_be_visible()
        def activate(cid):
            page.keyboard.press('F8')
            dialog=page.get_by_role('dialog')
            dialog.get_by_label('Empresa',exact=True).select_option(str(cid))
            dialog.get_by_label('Ano a fixar (opcional)').fill('2026')
            dialog.get_by_label('Competência a fixar (opcional)').select_option('11')
            dialog.get_by_role('button',name='Aplicar contexto').click()
            expect(dialog).to_have_count(0)
            expect(page.get_by_role('combobox',name='EMPRESA ATIVA',exact=True)).to_have_value(str(cid))
            assert page.request.get(url+'/api/session').json()['active_company_id']==cid
        def open_catalog():
            button=nav.locator('button[data-view=third-parties]')
            expect(button).to_be_attached()
            if not button.is_visible():button.locator('xpath=ancestor::details').locator('summary').click()
            expect(button).to_be_visible();button.click()
            expect(page.get_by_role('heading',name='Terceiros',exact=True)).to_be_visible()
        activate(case.a['id']);open_catalog()
        page.get_by_role('button',name='Novo terceiro').click()
        dialog=page.get_by_role('dialog')
        dialog.get_by_label('Nome *',exact=True).fill('Fornecedor global IE UI')
        dialog.get_by_label('CPF/CNPJ',exact=True).fill('11222333000181')
        dialog.get_by_label('Situação da inscrição estadual',exact=True).select_option('registered')
        for i,(uf,num,active) in enumerate([('BA','001234',0),('SP','000456',1),('SP','000457',2)]):
            dialog.get_by_role('button',name='Adicionar inscrição estadual').click()
            dialog.get_by_label('UF da inscrição',exact=True).nth(i).fill(uf)
            dialog.get_by_label('Número da inscrição',exact=True).nth(i).fill(num)
            dialog.get_by_label('Situação da inscrição',exact=True).nth(i).select_option(index=active)
        page.screenshot(path=str(out/'global-ie.png'),animations='disabled',full_page=True)
        dialog.get_by_role('button',name='Salvar cadastro').click()
        expect(dialog).to_have_count(0)
        row=page.locator('tbody tr').filter(has_text='Fornecedor global IE UI')
        expect(row).to_be_visible()
        with page.expect_response(lambda r:'/registrations/third-party/' in r.url and r.url.endswith('/use')) as use_response:
            row.get_by_role('button',name='Usar nesta empresa').click()
        response=use_response.value
        assert response.ok,response.text()
        expect(row.get_by_role('button',name='Usar nesta empresa')).to_have_count(0,timeout=15000)
        local=case.core.masters(case.a['id'],'participant')[0]
        assert [r['number'] for r in local['data']['profile']['state_registrations']]==['001234','000456','000457']
        assert [r['active'] for r in local['data']['profile']['state_registrations']]==[None,True,False]
        activate(case.b['id']);open_catalog()
        expect(row).to_be_visible()
        row.get_by_role('button',name='Editar').click()
        expect(dialog.get_by_label('Número da inscrição',exact=True).nth(0)).to_have_value('001234')
        dialog.get_by_label('Número da inscrição',exact=True).nth(0).fill('009999')
        dialog.get_by_role('button',name='Salvar cadastro').click()
        expect(dialog).to_have_count(0)
        with page.expect_response(lambda r:'/registrations/third-party/' in r.url and r.url.endswith('/use')) as use_response:
            row.get_by_role('button',name='Usar nesta empresa').click()
        response=use_response.value
        assert response.ok,response.text()
        expect(row.get_by_role('button',name='Usar nesta empresa')).to_have_count(0,timeout=15000)
        assert case.core.masters(case.a['id'],'participant')[0]==local
        assert case.core.masters(case.b['id'],'participant')[0]['data']['profile']['state_registrations'][0]['number']=='009999'
        page.screenshot(path=str(out/'vinculo-ie.png'),animations='disabled',full_page=True)
        assert not errors,errors
        browser.close()
    print('Chromium: F8 11/2026, três IEs com zeros e estados distintos; revisão global e novo vínculo em B; A preservada.')
finally:
    if server:server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
