"""Real embedded UI smoke with synthetic native fixture, desktop/mobile, no Core server."""
import json
import asyncio
from contextlib import asynccontextmanager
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
    # Controlled OpenAI wire fixture: real host routes/UI, no paid API call.
    import httpx
    fixture.app.state.assistant_operator.state()
    ai = fixture.app.state.assistant_operator.ai
    def protocol(request):
        if request.url.path == '/v1/audio/transcriptions':
            return httpx.Response(200, json={'text': 'Transcrição de homologação para revisar.'})
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': 'gpt-protocol-fixture'}, {'id': 'audio-protocol-fixture'}]})
        return httpx.Response(200, json={'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
            'content': [{'type': 'output_text', 'text': 'Olá! Esta resposta valida o protocolo de conversa em homologação.'}]}]})
    ai.transport = httpx.MockTransport(protocol)
    ai.configure({'revision': 0, 'api_key': 'test-not-real-key', 'model': 'gpt-protocol-fixture', 'enabled': True, 'voice_enabled': True, 'transcription_model': 'audio-protocol-fixture'})
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    address = f'http://127.0.0.1:{sock.getsockname()[1]}'
    @asynccontextmanager
    async def assistant_lifespan(app):
        task = asyncio.create_task(app.state.assistant_operator_worker())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    fixture.app.router.lifespan_context = assistant_lifespan
    server = Server(Config(fixture.app, lifespan='on', access_log=False, log_level='error'))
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
            browser = runtime.chromium.launch(executable_path=sys.argv[1] if len(sys.argv)>1 else None, args=['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'])
            for name, width in [('desktop', 1440), ('mobile', 390)]:
                page = browser.new_page(viewport={'width': width, 'height': 900}, locale='pt-BR', permissions=['microphone'])
                page.context.add_cookies([{'name': 'escritura_session', 'value': fixture.client.cookies['escritura_session'],
                    'url': address, 'httpOnly': True, 'sameSite': 'Strict'}])
                errors, external, assistant_requests = [], [], []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('request', lambda req: external.append(req.url) if not req.url.startswith(address) else None)
                page.on('request', lambda req: assistant_requests.append(req.url) if '/assistant/v2/' in req.url else None)
                page.goto(address, wait_until='networkidle')
                # A fresh session without a company must still expose the agent.
                # Its entry guide cannot send contextless requests to the Core.
                page.get_by_role('button', name='Limpar empresa, ano e competência (F9)', exact=True).click()
                expect(page.locator('#active-company')).to_have_value('')
                launcher = page.get_by_role('button', name='Abrir assistente', exact=True)
                expect(launcher).to_have_attribute('aria-label', 'Abrir assistente')
                expect(launcher).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), name
                page.screenshot(path=str(evidence/(name+'-entry.png')), full_page=True)
                launcher.click()
                guide = page.get_by_role('dialog', name='Assistente integrado', exact=True)
                expect(guide.get_by_text('Selecione uma empresa e confira a competência', exact=False)).to_be_visible()
                assert not assistant_requests, assistant_requests
                page.keyboard.press('Escape')
                expect(guide).not_to_be_visible()
                launcher.click()
                guide.get_by_role('button', name='Selecionar empresa e competência').click()
                context = page.get_by_role('dialog', name='Empresa, ano e competência', exact=True)
                context.get_by_label('Empresa', exact=True).select_option(str(fixture.a['id']))
                context.get_by_role('button', name='Aplicar contexto', exact=True).click()
                expect(context).not_to_be_visible()
                expect(page.locator('#active-company')).to_have_value(str(fixture.a['id']))
                launcher.click()
                dialog = page.get_by_role('dialog', name='Assistente integrado')
                expect(dialog).to_be_visible()
                expect(dialog.locator('.argws-context')).to_contain_text('Competência livre')
                expect(dialog.get_by_label('Operação autorizada')).not_to_be_visible()
                replies=dialog.get_by_text('Olá! Esta resposta valida o protocolo', exact=False)
                expect(dialog.get_by_role('button', name='Enviar', exact=True)).to_be_enabled()
                previous_replies=replies.count()
                dialog.get_by_label('Mensagem para o assistente').fill('Consultar documentos desta competência')
                dialog.get_by_role('button', name='Enviar', exact=True).click()
                expect(replies).to_have_count(previous_replies+1)
                expect(replies.last).to_be_visible()
                for followup in ('E no período anterior?', 'Continue com o período solicitado.'):
                    dialog.get_by_label('Mensagem para o assistente').fill(followup)
                    expect(dialog.get_by_role('button', name='Enviar', exact=True)).to_be_enabled()
                    dialog.get_by_role('button', name='Enviar', exact=True).click()
                    previous_replies += 1
                    expect(replies).to_have_count(previous_replies+1)
                if width > 600:
                    pane = dialog
                    before = pane.bounding_box()
                    dialog.get_by_role('button', name='Mover conversa', exact=True).press('Alt+ArrowLeft')
                    assert pane.bounding_box()['x'] < before['x']
                    dialog.get_by_role('button', name='Redimensionar conversa', exact=True).press('Alt+ArrowLeft')
                    assert pane.bounding_box()['width'] < before['width']
                draft = dialog.get_by_label('Mensagem para o assistente')
                draft.fill('Texto já digitado.')
                dialog.get_by_role('button', name='Gravar mensagem de voz', exact=True).click()
                expect(dialog.get_by_text('Gravando', exact=True)).to_be_visible()
                page.wait_for_timeout(400)
                with page.expect_response(lambda response: response.url.endswith('/assistant/v2/transcriptions')) as transcription:
                    dialog.get_by_role('button', name='Concluir gravação', exact=True).click()
                assert transcription.value.status == 200, transcription.value.text()
                expect(draft).to_have_value('Texto já digitado.\nTranscrição de homologação para revisar.')
                expect(dialog.get_by_text('Pronto para enviar · revise o texto abaixo', exact=True)).to_be_visible()
                expect(dialog.get_by_role('button', name='Enviar', exact=True)).to_be_enabled()
                draft.fill('')
                xml = (Path(__file__).resolve().parents[1]/'tests/fixtures/nfe_ficticia.xml').read_bytes()
                xml = xml.replace(b'12345678000195', fixture.a['tax_id'].encode())
                with page.expect_file_chooser() as chooser:
                    dialog.get_by_role('button', name='Anexar arquivos', exact=True).click()
                with page.expect_response(lambda response: response.url.endswith('/assistant/v2/attachments') and response.request.method=='POST') as upload:
                    chooser.value.set_files({'name': 'exemplo-ficticio.xml', 'mimeType': 'application/xml', 'buffer': xml})
                assert upload.value.status==200, upload.value.text()
                expect(dialog.get_by_text('exemplo-ficticio.xml ·', exact=False)).to_be_visible()
                expect(dialog.get_by_role('checkbox', name='exemplo-ficticio.xml ·', exact=False)).to_be_checked()
                with page.expect_response(lambda response: response.url.endswith('/assistant/v2/attachments/analyze')) as analysis:
                    dialog.get_by_role('button', name='Analisar seleção').click()
                assert analysis.value.json()['drafts'], analysis.value.json()
                expect(dialog.get_by_role('button', name='Revisar documentos selecionados')).to_be_visible()
                dialog.get_by_role('button', name='Revisar documentos selecionados').click()
                expect(dialog.get_by_role('button', name='Preparar prévia')).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), name
                page.screenshot(path=str(evidence/(name+'.png')), full_page=True)
                page.keyboard.press('Escape')
                expect(dialog).not_to_be_visible()
                # Change the actual native preference, then reopen the avatar.
                # A new period must have its own private conversation, including
                # when the underlying session month differs from that preference.
                page.get_by_role('button', name='Fixar empresa, ano e competência (F8)', exact=True).click()
                context.get_by_label('Ano a fixar (opcional)').fill('2026')
                context.get_by_label('Competência a fixar (opcional)').select_option('09')
                context.get_by_role('button', name='Aplicar contexto', exact=True).click()
                expect(context).not_to_be_visible()
                with page.expect_response(lambda response: response.url.endswith('/assistant/v2/catalog')) as fixed_catalog:
                    launcher.click()
                assert fixed_catalog.value.json()['context']['period'] == '2026-09'
                expect(dialog.locator('.argws-context')).to_contain_text('2026-09')
                expect(dialog.get_by_text('exemplo-ficticio.xml ·', exact=False)).not_to_be_visible()
                page.keyboard.press('Escape')
                expect(dialog).not_to_be_visible()
                assert not errors, errors
                assert not external, external
                page.close()
            browser.close()
        with fixture.core.db.read() as conn:
            assert conn.execute('SELECT COUNT(*) FROM documents').fetchone()[0] == 0
        (evidence/'result.json').write_text(json.dumps({'desktop': True, 'mobile': True, 'chat': True, 'model_protocol_fixture': True,
            'visible_without_company': True, 'native_context_picker': True, 'no_contextless_core_requests': True,
            'three_consecutive_messages': True, 'draggable_resizable_conversation': True, 'free_and_fixed_competence': True, 'private_conversation_after_period_change': True,
            'private_upload_analysis': True, 'native_records_before_approval': 0, 'external_requests': 0}, indent=2)+'\n')
        (evidence/'failure.json').unlink(missing_ok=True)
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
