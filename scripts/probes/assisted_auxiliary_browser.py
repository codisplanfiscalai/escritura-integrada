"""Render an archived fiscal original in the conference viewer without leaving the section."""
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
import uvicorn

from scripts.browser_assisted_v2 import open_view

OUT = Path('artifacts/browser-assisted-v2/previa-documental')


def check_viewer(browser, url, width):
    context = browser.new_context(viewport={'width':width, 'height':920}, locale='pt-BR')
    unexpected = []

    def local_reads(route):
        request = route.request
        if not request.url.startswith(url + '/') or ('/assisted' in request.url and request.method != 'GET'):
            unexpected.append((request.method, request.url))
            route.abort()
        else:
            route.continue_()

    context.route('**/*', local_reads)
    page = context.new_page()
    page.on('pageerror', lambda error: unexpected.append(str(error)))
    page.goto(url)
    page.get_by_role('button',name='Entrar na demonstração').click()
    if width < 600:
        page.get_by_role('button',name='Abrir navegação').click()
    # Reuse the same app controls as the assisted assessment browser suite.
    open_view(page, url, authenticated=True)
    guide = page.get_by_role('tab',name='Conferência',exact=True)
    guide.click()
    search = page.get_by_role('searchbox',name='Documento')
    search.fill('')
    row = page.get_by_role('region',name='Valores fiscais por documento').get_by_role('button').first
    expect(row).to_be_visible()
    term = row.inner_text().strip()
    search.fill(term)
    expect(row).to_be_visible()
    row.click()
    detail = page.locator('.rtc-document-detail')
    action = detail.get_by_role('button',name='Visualizar documento',exact=True)
    expect(action).to_be_visible()
    with page.expect_response(lambda response: '/assisted/document-auxiliary?' in response.url) as received:
        action.click()
    assert received.value.status == 200, received.value.text()[:500]
    viewer = page.get_by_role('dialog',name='DANFE',exact=True)
    expect(viewer.locator('canvas')).to_be_visible(timeout=20000)
    page.screenshot(path=OUT / f'danfe-{width}.png', animations='disabled')
    page.keyboard.press('Escape')
    expect(viewer).to_have_count(0)
    expect(action).to_be_focused()
    expect(detail).to_be_visible()
    if width < 600:
        detail.get_by_role('button',name='Voltar à lista').click()
    else:
        detail.get_by_role('button',name='Fechar detalhe').click()
    expect(guide).to_have_attribute('aria-selected','true')
    expect(search).to_have_value(term)
    expect(row).to_be_focused()
    assert not unexpected, unexpected
    context.close()
    print(f'Prévia DANFE renderizada em {width} px. Esc preservou seleção e foco e o retorno manteve o filtro.')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='escritura-auxiliary-') as folder, socket.socket() as listener:
        with patch.dict(os.environ, {'ESCRITURA_DATA_DIR':folder,'ESCRITURA_DATABASE_BACKEND':'sqlite','ESCRITURA_DEMO':'1'}):
            from app.api import create_app
            from app.assisted_store import BETA, xml_file
            from tests.test_document_preview import synthetic_xml
            app = create_app(data_dir=folder,demo=True)
        with app.state.db.transaction() as conn:
            company = conn.execute('SELECT id,tax_id FROM companies ORDER BY code').fetchone()
            raw = synthetic_xml('auditor_demo',company['tax_id']).replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
            raw = raw.replace(b'2026-01-15',b'2026-11-15')
            xml_file(conn,company['id'],BETA,raw,'fixture','DF-e')
        listener.bind(('127.0.0.1',0))
        url = f'http://127.0.0.1:{listener.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app,lifespan='off',log_level='error'))
        thread = threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.08)
            else:
                raise RuntimeError('Servidor local indisponível.')
            with sync_playwright() as playwright:
                executable = os.getenv('ESCRITURA_TEST_BROWSER')
                config = {'executable_path':executable} if executable else {'channel':'chromium'}
                browser = playwright.chromium.launch(headless=True,**config)
                for width in (1500,390):
                    check_viewer(browser,url,width)
                browser.close()
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == '__main__':
    main()
