"""Chromium, Vue, SQLite and a disposable demo. The portal transport stays disabled."""
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from unittest.mock import patch
from zipfile import ZipFile

import uvicorn
from playwright.sync_api import expect, sync_playwright

OUT = Path(__file__).resolve().parents[2] / "artifacts" / "browser-nfce-batch"


def exercise(browser, url):
    page = browser.new_page(viewport={"width":1440, "height":1000})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.get_by_role("button", name="Entrar na demonstração").click()
    expect(page.get_by_role("heading", name="Visão geral", exact=True)).to_be_visible()
    session = page.request.get(url+"/api/session").json()
    csrf = {"X-CSRF-Token":session["csrf_token"]}
    cid, period = session["active_company_id"], session["period"]
    est = next(r["tax_id"] for r in page.request.get(url+"/api/companies").json() if r["id"]==cid)
    company = url+f"/api/companies/{cid}"

    def post(path, body, headers):
        result=page.request.post(path, data=body, headers=headers)
        assert result.ok, result.text()
        return result.json()

    station=post(company+"/integrations/monitor", {"name":"Estação de teste","policy":{"mode":"local","science":False,
        "services":[],"nfce_ba_svrs":{"enabled":True}}}, csrf)
    binding={"Authorization":"Bearer "+station["token"]}
    cap=post(url+"/integrations/v1/monitor/capabilities", {"protocol_version":1,"monitor_version":"browser-test",
        "platform":"windows","worker_instance_id":"a"*32,"capabilities":["nfce_ba_svrs_v1"],
        "health":{"certificate":"ready","interactive_session":True,"webview2_runtime":"not_required",
                  "pending_bytes":0,"free_disk_bytes":1000000000}},binding)
    assert "Aguardando o Monitor Windows" in cap["nfce_ba_svrs"]["reason"]
    keys=[]
    for i in range(13):
        prefix="29"+period[2:4]+period[5:7]+est+"65001"+str(i).zfill(18)
        rem=sum((ord(c)-48)*(n%8+2) for n,c in enumerate(reversed(prefix)))%11
        keys.append(prefix+str(11-rem if rem>1 else 0))
    post(company+"/fiscal-sources/svrs-keys",dict(period=period,source="txt",text="\n".join(keys)),csrf)
    nav=page.get_by_role("navigation",name="Navegação principal")
    tab=nav.get_by_role("button",name="NFC-e BA / SVRS",exact=True,include_hidden=True)
    parent=tab.locator("xpath=ancestor::details")
    if parent.count() and parent.get_attribute("open") is None: parent.locator("summary").click()
    tab.click()
    area=page.get_by_role("region",name="Coleta de NFC-e pelo Monitor")
    area.get_by_role("button",name="Obter pelo Monitor").click()
    modal=page.get_by_role("dialog")
    expect(modal.get_by_label("Seleção")).to_have_value("all_pending")
    expect(modal.get_by_role("button",name="Iniciar coleta")).to_be_enabled()
    modal.get_by_role("button",name="Iniciar coleta").click()
    expect(area.get_by_text("Total 13 · Pendentes 13",exact=False)).to_be_visible()
    expect(area.get_by_text("Aguardando o Monitor Windows com o coletor SVRS aberto na bandeja.",exact=True)).to_be_visible()
    area.get_by_role("button",name="Pausar").click()
    expect(area.get_by_text("Pausado",exact=False)).to_be_visible()
    area.get_by_role("button",name="Retomar",exact=True).click()
    expect(area.get_by_role("button",name="Pausar")).to_be_visible()
    page.screenshot(path=str(OUT/"lote-desktop.png"),full_page=True)
    page.set_viewport_size({"width":390,"height":844})
    assert page.locator("main").evaluate("el => el.scrollWidth <= el.clientWidth+1")
    area.get_by_role("button",name="Cancelar coleta").click()
    page.keyboard.press("Escape")
    expect(modal).to_have_count(0)
    area.get_by_role("button",name="Cancelar coleta").click()
    modal.get_by_role("button",name="Confirmar cancelamento").click()
    expect(area.get_by_text("Cancelados 13",exact=False)).to_be_visible()
    area.get_by_role("button",name="Exportar lote em ZIP").click()
    with page.expect_download(timeout=45000) as downloading:
        area.get_by_role("button",name="Baixar parte 1",exact=False).click(timeout=45000)
    with ZipFile(downloading.value.path()) as archive:
        assert archive.namelist()==["manifesto.json"]
        entries=json.loads(archive.read("manifesto.json"))["entries"]
        assert {e["access_key"] for e in entries}==set(keys) and all(e["result"]=="canceled" for e in entries)
    page.screenshot(path=str(OUT/"lote-celular.png"),full_page=True)
    assert not errors,errors
    page.close()


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        with patch.dict(os.environ, {"ESCRITURA_DATA_DIR":folder,"ESCRITURA_DATABASE_BACKEND":"sqlite","ESCRITURA_DEMO":"1"}):
            from app.api import create_app
            app=create_app(data_dir=folder,demo=True)
        with app.state.db.transaction() as conn: conn.execute("UPDATE companies SET state='BA'")
        listener.bind(("127.0.0.1",0))
        server=uvicorn.Server(uvicorn.Config(app,log_level="error"))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.1)
            assert server.started
            with sync_playwright() as engine:
                executable=os.getenv("ESCRITURA_TEST_BROWSER")
                args={"executable_path":executable} if executable else {"channel":"chromium"}
                browser=engine.chromium.launch(headless=True,**args)
                exercise(browser,f"http://127.0.0.1:{listener.getsockname()[1]}")
                print(f"Chromium {browser.version}: 13 chaves, pausa, retomada, cancelamento, manifesto ZIP, desktop e celular OK.")
                browser.close()
        finally:
            server.should_exit=True
            thread.join(10)


if __name__=="__main__":
    main()
