"""Real embedded UI smoke with synthetic native fixture, desktop/mobile, no Core server."""
import json
from pathlib import Path
import socket
import threading
import time
import sys

from playwright.sync_api import sync_playwright, expect
from uvicorn import Config, Server
from test_core import CoreApiTests


def main():
    fixture = CoreApiTests()
    fixture.setUp()
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    address = f'http://127.0.0.1:{sock.getsockname()[1]}'
    server = Server(Config(fixture.app, lifespan='off', access_log=False, log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    evidence = Path('qa-artifacts/assistant-embedded')
    evidence.mkdir(parents=True, exist_ok=True)
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.04)
        assert server.started
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(executable_path=sys.argv[1] if len(sys.argv)>1 else None, args=['--no-sandbox'])
            for name, width in [('desktop', 1440), ('mobile', 390)]:
                page = browser.new_page(viewport={'width': width, 'height': 900})
                page.context.add_cookies([{'name': 'escritura_session', 'value': fixture.client.cookies['escritura_session'],
                    'url': address, 'httpOnly': True, 'sameSite': 'Strict'}])
                errors, external = [], []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('request', lambda req: external.append(req.url) if not req.url.startswith(address) else None)
                page.goto(address, wait_until='networkidle')
                page.get_by_role('button', name='Abrir assistente fiscal').click()
                dialog = page.get_by_role('dialog', name='Assistente integrado')
                expect(dialog).to_be_visible()
                expect(dialog.get_by_label('Operação autorizada').locator('option').first).to_have_text('Consultar documentos da competência')
                dialog.get_by_label('Mensagem para o assistente').fill('Consultar documentos desta competência')
                dialog.get_by_role('button', name='Enviar', exact=True).click()
                expect(dialog.get_by_text('Encontrei estas operações permitidas.', exact=False)).to_be_visible()
                xml = (Path(__file__).resolve().parents[1]/'tests/fixtures/nfe_ficticia.xml').read_bytes()
                xml = xml.replace(b'12345678000195', fixture.a['tax_id'].encode())
                dialog.get_by_label('Anexos em lote').set_input_files({'name': 'exemplo-ficticio.xml', 'mimeType': 'application/xml', 'buffer': xml})
                dialog.get_by_role('button', name='Anexar arquivos').click()
                expect(dialog.get_by_text('exemplo-ficticio.xml ·', exact=False)).to_be_visible()
                dialog.get_by_role('button', name='Analisar seleção').click()
                expect(dialog.get_by_role('button', name='Revisar documentos selecionados')).to_be_visible()
                dialog.get_by_role('button', name='Revisar documentos selecionados').click()
                expect(dialog.get_by_role('button', name='Preparar prévia')).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), name
                page.screenshot(path=str(evidence/(name+'.png')), full_page=True)
                page.keyboard.press('Escape')
                expect(dialog).not_to_be_visible()
                assert not errors, errors
                assert not external, external
                page.close()
            browser.close()
        with fixture.core.db.read() as conn:
            assert conn.execute('SELECT COUNT(*) FROM documents').fetchone()[0] == 0
        (evidence/'result.json').write_text(json.dumps({'desktop': True, 'mobile': True, 'chat': True,
            'private_upload_analysis': True, 'native_records_before_approval': 0, 'external_requests': 0}, indent=2)+'\n')
        print('Embedded Escriture: desktop/mobile, chat, attachment, editable preview and ESC passed; no external requests.')
    except Exception as exc:
        (evidence/'failure.json').write_text(json.dumps({'error': str(exc), 'synthetic_only': True}, ensure_ascii=False, indent=2)+'\n')
        try:
            if 'page' in locals() and not page.is_closed():
                page.screenshot(path=str(evidence/'failure.png'), full_page=True)
        except Exception:
            pass
        raise
    finally:
        server.should_exit = True
        thread.join(10)
        fixture.tearDown()


if __name__ == '__main__': main()
