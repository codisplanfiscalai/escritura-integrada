"""Exercita o Service Worker original e a migração do cache em Chromium com perfil descartável."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Assets(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    handler = partial(Assets, directory=str(ROOT / 'dist'))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=os.environ.get('ESCRITURA_TEST_BROWSER'),
                                     args=['--no-proxy-server'])
        try:
            port = server.server_port
            web = browser.new_page()
            web.goto(f'http://127.0.0.1:{port}/')
            web.wait_for_function('navigator.serviceWorker.controller !== null')

            origin = f'http://tauri.localhost:{port}'
            native = browser.new_context()
            page = native.new_page()
            page.goto(origin + '/offline.html?instalacao=anterior')
            page.evaluate("""async () => {
                localStorage.setItem('preferencia-aceite', 'preservada');
                await navigator.serviceWorker.register('/sw.js');
                await navigator.serviceWorker.ready;
            }""")
            page.wait_for_function('navigator.serviceWorker.controller !== null')
            # A ponte simulada apenas identifica o runtime. Os pacotes nativos exercitam o IPC real.
            native.add_init_script("""window.__TAURI_INTERNALS__ = {
                invoke: () => new Promise(() => {}), transformCallback: () => 1
            };""")
            native.add_init_script(path=ROOT / 'src-tauri/src/sync/recover-webview.js')
            page.goto(origin + '/offline.html#/login', wait_until='commit')
            page.wait_for_url('**/index.html#/login')
            page.wait_for_function('document.body?.dataset.templateAppMounted === "true"')
            assert page.evaluate("localStorage.getItem('preferencia-aceite')") == 'preservada'
            assert page.evaluate('navigator.serviceWorker.getRegistrations().then(r => r.length)') == 0
            page.reload()
            page.wait_for_function('document.body?.dataset.templateAppMounted === "true"')
            assert page.evaluate('navigator.serviceWorker.getRegistrations().then(r => r.length)') == 0
            assert web.evaluate('navigator.serviceWorker.getRegistrations().then(r => r.length)') == 1
            print('PWA com cache offline ativo. WebView recuperada na reabertura com as preferências preservadas.')
        finally:
            browser.close()
            server.shutdown()


if __name__ == '__main__':
    main()
