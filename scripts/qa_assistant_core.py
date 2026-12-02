"""Local, synthetic interop against a checked-out Assistant Core; no remote service.

Usage: PYTHONPATH=.:tests python scripts/qa_assistant_core.py /path/to/assistant-core
"""
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import httpx

from test_assistant_core import ENV, HEADER, SECRET, AssistantTests, entry


class Interop(AssistantTests):
    # Reuse only fixture methods, not MockTransport for the interoperability run.
    def setUp(self):
        pass

    def test_reception_against_real_core(self):
        pass

    def establish(self):
        import test_core
        fixture_class = test_core.CoreApiTests
        fixture_class.setUp(self)
        self.addCleanup(fixture_class.tearDown, self)


def inspect_browser(fixture, executable):
    from playwright.sync_api import expect, sync_playwright
    from uvicorn import Config, Server
    from test_core import CoreApiTests
    created = fixture.client.post(fixture.scope('/documents'), json=CoreApiTests.document(fixture, 'BROWSER-BOOK'))
    assert created.status_code == 201, created.text
    doc = created.json()
    reviewed = fixture.client.post(fixture.scope(f'/documents/{doc["id"]}/review'),
                                  json={'version':doc['version'], 'reason':'Conferência pelo navegador de teste'})
    assert reviewed.status_code == 200, reviewed.text
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    address = f'http://127.0.0.1:{sock.getsockname()[1]}'
    server = Server(Config(fixture.app, lifespan='off', access_log=False, log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.04)
        assert server.started, 'Host sintético não iniciou.'
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(executable_path=executable, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 390, 'height': 800})
            page.context.add_cookies([{'name': 'escritura_session', 'value': fixture.client.cookies['escritura_session'],
                                       'url': address, 'httpOnly': True, 'sameSite': 'Strict'}])
            outbound = []
            page.on('request', lambda r: outbound.append((r.url, r.headers)))
            page.on("pageerror", lambda e: print("Erro UI sintética:", e))
            page.goto(address, wait_until='domcontentloaded')
            page.get_by_role('button', name='Abrir assistente', exact=True).click(timeout=15000)
            page.get_by_role('button', name='Mais opções do assistente').click()
            page.get_by_role('button', name='Configurações de IA').click()
            page.get_by_text('Compatibilidade da integração v1', exact=True).click()
            page.get_by_role('button', name='Abrir integração v1', exact=True).click()
            dialog = page.get_by_role('dialog', name='Assistente fiscal')
            expect(dialog).to_be_visible()
            dialog.get_by_role('button', name='Consultar pendências de XML').click()
            expect(dialog.get_by_role('heading', name='Pendências de XML')).to_be_visible()
            dialog.get_by_role('button', name='Prévia para revisar a escrituração').click()
            expect(dialog.get_by_role('heading', name='Prévia para conferência')).to_be_visible()
            expect(dialog.get_by_text('Nada foi gravado', exact=False)).to_be_visible()
            dialog.get_by_role('button', name='Escriturar documentos conferidos').click()
            dialog.get_by_role('checkbox', name='NF BROWSER-BOOK', exact=False).check()
            dialog.get_by_role('button', name='Avançar para conferência').click()
            expect(dialog.get_by_role('button', name='Confirmar escrituração')).to_be_disabled()
            with fixture.core.db.read() as conn:
                assert conn.execute('SELECT status FROM documents WHERE id=?', (doc['id'],)).fetchone()[0] == 'reviewed'
            dialog.get_by_label('Observação da escrituração').fill('Confirmação explícita no navegador')
            dialog.get_by_role('button', name='Confirmar escrituração').click()
            expect(dialog.get_by_text('Escrituração concluída: 1 documento(s).', exact=False)).to_be_visible()
            with fixture.core.db.read() as conn:
                assert conn.execute('SELECT status FROM documents WHERE id=?', (doc['id'],)).fetchone()[0] == 'booked'
            assert not any('v1/contracts' in url or 'authorization' in head for url, head in outbound)
            # Every first-party assistant request is same-origin, even when CORE URL is remote.
            assert any(url.startswith(address + '/api/companies/1/assistant/v1/actions/') for url, _ in outbound)
            page.keyboard.press('Escape')
            expect(dialog).not_to_be_visible()
            browser.close()
        print('Chromium 390px: painel embutido, ações locais e Escape; nenhum token/destino Core no browser')
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


def exercise(core_path, mode):
    scratch = Path(tempfile.mkdtemp(prefix='assistant-interop-'))
    try:
        bind = socket.socket()
        bind.bind(('127.0.0.1', 0))
        port = bind.getsockname()[1]
        bind.close()
        cmd = [os.environ.get('ASSISTANT_TEST_CORE_PYTHON', sys.executable), '-m', 'uvicorn', 'core.main:app', '--host', '127.0.0.1', '--port', str(port), '--no-access-log']
        if mode == 'tls':
            cert = str(scratch/'cert.pem')
            key = str(scratch/'key.pem')
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-keyout',key,
                            '-out',cert,'-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cmd.extend(['--ssl-keyfile', key, '--ssl-certfile', cert])
        origin = f'https://127.0.0.1:{port}' if mode == 'tls' else 'http://core:8000'
        own = {**ENV, 'ESCRITURA_ASSISTANT_URL': origin}
        grants = ['catalog', 'knowledge', 'action:xml_pending', 'action:bookkeeping_preview', 'action:book_document']
        env = {k: v for k, v in os.environ.items() if not k.startswith(('CORE_', 'OPENAI_'))}
        # Remove the Escriture working directory from import resolution in the Core.
        dependencies = [str(p.resolve()) for item in os.environ.get('PYTHONPATH', '').split(os.pathsep)
                        if (p := Path(item)).is_dir() and p.resolve().is_relative_to(Path.cwd()) and p.resolve() != Path.cwd() and p.name != 'tests']
        env['PYTHONPATH'] = os.pathsep.join([str(core_path), *dependencies])
        env.update(CORE_MODE='locked', CORE_KNOWLEDGE_PROVIDER='local',
                   CORE_STATE_FILE=str(scratch/'audit.sqlite'), CORE_HOST_ESCRITURE_SECRET=SECRET,
                   CORE_HOSTS_JSON=json.dumps({'escriture': {'secret_env': 'CORE_HOST_ESCRITURE_SECRET',
                                       'tenants': {'lab:1': {'admin': grants}}}}))
        process = subprocess.Popen(cmd, cwd=core_path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(100):
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.1):
                        break
                except OSError:
                    if process.poll() is not None:
                        raise RuntimeError('Core sintético não iniciou.')
                    time.sleep(.05)
            else:
                raise RuntimeError('Tempo de inicialização excedido.')
            real_client, resolve = httpx.Client, socket.getaddrinfo

            def client(**kwargs):
                if mode == 'tls':
                    kwargs['verify'] = ssl.create_default_context(cafile=cert)
                return real_client(**kwargs)

            def laboratory_dns(host, requested_port, *args, **kwargs):
                if (host, requested_port) == ('core', 8000):
                    return resolve('127.0.0.1', port, *args, **kwargs)
                return resolve(host, requested_port, *args, **kwargs)

            with patch.dict(os.environ, own), patch('app.assistant_core.httpx.Client', side_effect=client),                     patch('socket.getaddrinfo', side_effect=laboratory_dns):
                fixture = Interop('test_reception_against_real_core')
                try:
                    fixture.establish()
                    fixture.seed('synthetic-interop-key', [entry(1, 1, 'summary', 'summary'), entry(2, 2, 'full')])
                    def read(suffix):
                        response = fixture.client.get(fixture.endpoint(suffix), headers=HEADER)
                        assert response.status_code == 200, (response.status_code, response.text)
                        return response.json()
                    cat = read('catalog')
                    assert [a['id'] for a in cat['actions']] == ['xml_pending', 'bookkeeping_preview', 'book_document']
                    assert read('actions/xml_pending')['awaiting_xml'] == 1
                    preview = read('actions/bookkeeping_preview')
                    assert preview['eligible_for_review'] == 1 and preview['external_write'] is False
                    assert 'answer' in read('knowledge/bookkeeping')
                    from test_assistant_operations import AssistantOperationTests
                    doc = AssistantOperationTests.document_ready(fixture)
                    def execute(suffix, payload):
                        response = fixture.client.post(fixture.endpoint('operations/book-document/' + suffix), json=payload, headers=HEADER)
                        assert response.status_code == 200, response.text
                        return response.json()
                    booking = execute('preview', {'ids':[doc['id']]})
                    confirmation = {'preview_id':booking['id'], 'preview_hash':booking['preview_hash'], 'confirm':True,
                                    'reason':'Conferência sintética entre Core e Escriture'}
                    assert execute('confirm', confirmation)['completed']
                    assert execute('confirm', confirmation)['duplicate']
                    chrome = os.environ.get('ESCRITURA_ASSISTANT_TEST_CHROMIUM')
                    if chrome and mode == 'tls':
                        inspect_browser(fixture, chrome)
                finally:
                    fixture.doCleanups()
            import sqlite3
            with sqlite3.connect(scratch/'audit.sqlite') as db:
                calls = db.execute('SELECT app,tenant,subject,scope,result FROM audit ORDER BY id').fetchall()
                assert all(a == 'escriture' and t == 'lab:1' and s == 'lab:1' and r == 'accepted'
                           for a,t,s,_,r in calls)
                observed = [scope for _,_,_,scope,_ in calls]
                assert observed[:7] == ['catalog','catalog','action:xml_pending','catalog','action:bookkeeping_preview','catalog','knowledge']
                assert observed.count('action:book_document') >= 3
            print(mode + ': sessão, consultas, fontes operacionais e escrituração confirmada/idempotente no banco descartável OK')
        finally:
            process.terminate()
            process.communicate(timeout=10)
    finally:
        import shutil
        shutil.rmtree(scratch)


if __name__ == '__main__':
    if len(sys.argv) != 2 or not (Path(sys.argv[1])/'core/main.py').is_file():
        raise SystemExit(__doc__)
    for path_mode in ('tls', 'private-dns'):
        exercise(Path(sys.argv[1]).resolve(), path_mode)
