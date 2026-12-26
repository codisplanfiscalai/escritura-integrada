"""Synthetic end-to-end export of the ECD opening review from Contábil > SPED."""
import json
import os
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright
from tests.test_ecd_opening_trace import OpeningTraceTests

out = Path(os.environ.get('ESCRITURA_ECD_OPENING_BROWSER_ARTIFACTS', 'artifacts/ecd-opening'))
out.mkdir(parents=True, exist_ok=True)
case = OpeningTraceTests('test_default_byte_identical_and_missing_distinct_from_zero')
case.setUp()
server = None
try:
    case.create('previous','2024-12-31','10.01')
    batch, jid = case.import_opening()
    def domain_rows():
        with case.core.db.read(snapshot=True) as conn:
            return {table:[tuple(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY id')] for table in ('journals','journal_lines','module_imports')}
    before = domain_rows()
    server = uvicorn.Server(uvicorn.Config(case.app, host='127.0.0.1', port=0, log_level='error', lifespan='off'))
    worker = threading.Thread(target=server.run, daemon=True); worker.start()
    for _ in range(100):
        if server.started: break
        time.sleep(.1)
    else: raise RuntimeError('Servidor sintético indisponível.')
    url = f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ['ESCRITURA_TEST_BROWSER'])
        context = browser.new_context(viewport={'width':1440,'height':950},locale='pt-BR',accept_downloads=True)
        context.add_cookies([dict(name='escritura_session',value=case.client.cookies['escritura_session'],url=url)])
        page = context.new_page(); page.set_default_timeout(12000)
        errors = []; page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role('navigation',name='Navegação principal')
        expect(nav).to_be_visible()
        button=nav.locator('button[data-view=accounting-sped]')
        expect(button).to_be_attached()
        if not button.is_visible():button.locator('xpath=ancestor::details').locator('summary').click()
        expect(button).to_be_visible();button.click()
        expect(page.get_by_role('tab',name='ECD',exact=True)).to_be_visible()
        checkbox=page.get_by_label('Incluir conferência de abertura',exact=False)
        expect(checkbox).not_to_be_checked()
        download=page.get_by_role('link',name='Exportar dados preparatórios')
        assert 'include_opening_trace' not in download.get_attribute('href')
        checkbox.check()
        assert 'include_opening_trace=true' in download.get_attribute('href')
        page.screenshot(path=str(out/'conferencia-abertura.png'),animations='disabled')
        with page.expect_download() as item:
            download.click()
        received = json.loads(item.value.path().read_text())
        trace = received['snapshot']['opening_continuity_trace']
        assert trace['opening_sources'][0]['journal_id']==jid
        assert trace['opening_sources'][0]['sources'][0]['fingerprint']==batch['fingerprint']
        row=next(r for r in trace['opening_days'][0]['rows'] if r['account_id']==case.aid['3'])
        assert row['recorded_before_day']['cents']=='1001'
        assert row['opening_signed_movement']['cents']=='1234'
        assert row['recorded_after_day']['cents']=='2235'
        assert row['ecd_i155_opening'] is None
        assert not trace['complete_ecd'] and not trace['writes_data']
        (out/'export-example.json').write_text(json.dumps(trace,indent=2,ensure_ascii=False))
        assert not errors,errors
        browser.close()
    # Session refresh may change session/audit timestamps; verify actual domain data.
    assert before==domain_rows()
    assert len(case.core.journals(case.a['id'],year=2025))==1
    with case.core.db.read() as conn:
        assert conn.execute('SELECT count(*) FROM module_imports WHERE company_id=?',(case.a['id'],)).fetchone()[0]==1
    print('Chromium: exportação ECD pela tela Contábil > SPED; abertura importada 12,34, saldo observado anterior 10,01, posterior 22,35; sem saldo ECD atestado.')
finally:
    if server:
        server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
