"""Navega na aplicação real usando a mesma empresa sintética do aceite de recepção."""
import os
import re
import socket
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_integration_intake import PostgresIntakeTests


def capture(app, cookies, output, company_name):
    output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        server = uvicorn.Server(uvicorn.Config(app, lifespan='off', log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(80):
                if server.started:
                    break
                time.sleep(0.1)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
                context = browser.new_context(viewport={'width': 1620, 'height': 1120}, locale='pt-BR')
                context.add_cookies([{'name': k, 'value': v, 'url': url} for k, v in cookies.items()])
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(url)
                navigation = page.get_by_role('navigation', name='Navegação principal')
                menu = navigation.get_by_role('button', name='Apuração assistida', exact=True, include_hidden=True)
                expect(menu).to_be_attached()
                section = menu.locator('xpath=ancestor::details')
                if section.count() and section.get_attribute('open') is None:
                    section.locator('summary').click()
                menu.click()
                expect(page.get_by_role('heading', name='Valores dos XMLs pendentes')).to_be_visible()
                page.get_by_role('tab', name='Integrações', exact=True).click()
                page.get_by_role('tab', name='Recepção de integrações', exact=True).click()
                page.get_by_role('button', name=re.compile(r'^misto\.zip')).click()
                expect(page.get_by_text('ilegivel.xml', exact=True)).to_be_visible()
                expect(page.get_by_text('livro.bin', exact=True)).to_be_visible()
                page.screenshot(path=output/'Recepcao_do_lote.png', animations='disabled')
                page.get_by_role('tab', name='Modelos e leiautes', exact=True).click()
                expect(page.get_by_role('heading', name='Modelos e leiautes de recepção')).to_be_visible()
                page.get_by_role('tablist', name='Apuração assistida').get_by_role('tab', name='Visão geral').click()
                expect(page.get_by_role('heading', name='Valores dos XMLs pendentes')).to_be_visible()
                page.screenshot(path=output/'Apuracao_Assistida_no_Escritura.png', animations='disabled')
                companies=navigation.get_by_role('button',name='Empresas',exact=True,include_hidden=True)
                group=companies.locator('xpath=ancestor::details')
                if group.count() and group.get_attribute('open') is None:
                    group.locator('summary').click()
                companies.click()
                page.get_by_role('button',name='Editar empresa '+company_name,exact=True).click()
                page.get_by_role('tab',name='Monitor Escriture',exact=True).click()
                page.get_by_role('button',name='Nova instalação').click()
                page.get_by_label('Nome da instalação').fill('Coleta da matriz')
                expect(page.get_by_label('Código IBGE da UF')).to_have_value('SP · 35')
                page.get_by_label('NF-e',exact=True).check()
                page.get_by_role('button',name='Criar instalação e emitir token').click()
                page.get_by_role('button',name='Ocultar token').click()
                expect(page.get_by_text('Coleta da matriz',exact=True)).to_be_visible()
                page.get_by_role('row').filter(has_text='Coleta da matriz').get_by_role('button',name='Configurar').click()
                expect(page.get_by_label('Código IBGE da UF')).to_have_value('SP · 35')
                expect(page.get_by_label('NF-e',exact=True)).to_be_checked()
                page.get_by_label('Registrar Ciência da Emissão').uncheck()
                page.get_by_role('button',name='Salvar configuração').click()
                page.get_by_role('row').filter(has_text='Coleta da matriz').get_by_role('button',name='Configurar').click()
                expect(page.get_by_label('Registrar Ciência da Emissão')).not_to_be_checked()
                page.screenshot(path=output/'Monitor_Escriture_empresa.png', animations='disabled')
                browser.close()
                assert not errors, errors
        finally:
            server.should_exit = True
            thread.join(5)


def main():
    if not os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'):
        raise RuntimeError('Informe um PostgreSQL de teste descartável.')
    case = PostgresIntakeTests('test_mixed_receipt_scope_and_replay')
    case.setUp()
    try:
        case.test_mixed_receipt_scope_and_replay()
        capture(case.app, case.client.cookies, Path('artifacts/recepcao'),case.a['name'])
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == '__main__':
    main()
