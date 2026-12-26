"""Real UI with a synthetic F8 period and separately reviewed supplier credits."""
import os
from pathlib import Path
import threading
import time
import uvicorn
from playwright.sync_api import expect,sync_playwright
from tests.test_product_analysis import ProductAnalysisTests

out=Path(os.environ.get("ESCRITURA_PRICING_ARTIFACTS","artifacts/pricing-transition"))
out.mkdir(parents=True,exist_ok=True)
case=ProductAnalysisTests("test_cartilha_pricing_transition_and_fixed_expense")
case.setUp()
server=None
try:
    sku=case.product("CARTILHA")
    case.book("PC","CARTILHA","Alfa","2026-11-01",1,"70",mid=sku)
    case.book("PB","CARTILHA","Beta","2026-11-02",1,"70",mid=sku)
    case.book("VC","CARTILHA","Cliente","2026-11-03",1,"100","5102",mid=sku)
    case.control("policy",master_id=sku,**{"from":"2026-11"},purchase_credit="0",tax_rate="0",expense_rate="0")
    case.control("pricing",master_id=sku,**{"from":"2027-01"},margin_pct="20",regime="regular",
                 inside="0",ibs="0.10",cbs="10.40",taxable="100",expense="0",fixed_expense="10",
                 commission="0",basis="operation",commission_basis="operation",buyer_credit="100")
    before=case.core.documents(case.a["id"],"2026-11")
    server=uvicorn.Server(uvicorn.Config(case.app,host="127.0.0.1",port=0,log_level="error",lifespan="off"))
    worker=threading.Thread(target=server.run,daemon=True);worker.start()
    for i in range(100):
        if server.started:break
        time.sleep(.1)
    else:raise RuntimeError("Servidor indisponível.")
    url=f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True,executable_path=os.environ["ESCRITURA_TEST_BROWSER"])
        ctx=b.new_context(viewport={"width":1440,"height":1000},locale="pt-BR")
        ctx.add_cookies([dict(name="escritura_session",value=case.client.cookies["escritura_session"],url=url)])
        page=ctx.new_page();page.set_default_timeout(15000)
        errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url)
        nav=page.get_by_role("navigation",name="Navegação principal")
        expect(nav).to_be_visible()
        page.keyboard.press("F8")
        dialog=page.get_by_role("dialog")
        dialog.get_by_label("Empresa",exact=True).select_option(str(case.a["id"]))
        dialog.get_by_label("Ano a fixar (opcional)").fill("2026")
        dialog.get_by_label("Competência a fixar (opcional)").select_option("11")
        dialog.get_by_role("button",name="Aplicar contexto").click()
        expect(dialog).to_have_count(0)
        button=nav.locator("button[data-view=pricing-projection]")
        expect(button).to_be_attached()
        if not button.is_visible():button.locator("xpath=ancestor::details").locator("summary").click()
        expect(button).to_be_visible();button.click()
        panel=page.locator(".projection:visible")
        expect(panel.get_by_role("heading",name="Precificação automática")).to_be_visible()
        expect(page.get_by_label("Filtros aplicados")).to_contain_text("11/2026")
        target=panel.get_by_label("Competência projetada")
        target.fill("01/2027")
        expect(panel.locator(".suggested-price")).to_contain_text("R$ 100,00")
        expect(panel.get_by_text("IBS/CBS apenas em teste",exact=False)).to_be_visible()
        panel.get_by_text("Comparar últimas compras por fornecedor",exact=False).click()
        expect(panel.get_by_role("cell",name="Alfa",exact=True)).to_be_visible()
        expect(panel.get_by_role("cell",name="Beta",exact=True)).to_be_visible()
        page.screenshot(path=str(out/"janeiro.png"),animations="disabled",full_page=True)
        target.fill("03/2027")
        expect(panel.locator(".suggested-price")).to_contain_text("R$ 110,50")
        expect(panel.get_by_text("IBS/CBS apenas em teste",exact=False)).to_have_count(0)
        page.screenshot(path=str(out/"marco.png"),animations="disabled",full_page=True)
        panel.get_by_role("button",name="Ajustar manualmente").click()
        expect(panel.get_by_label("Despesa fixa por unidade (R$)")).to_have_value("10")
        panel.get_by_role("button",name="Calcular ajuste").click()
        expect(panel.get_by_text("110,50",exact=False)).to_be_visible()
        assert not errors,errors
        b.close()
    assert before==case.core.documents(case.a["id"],"2026-11")
    print("Chromium: F8 11/2026, janeiro R$100,00 sem acréscimo de teste; março R$110,50; comparativo de fornecedores e despesa fixa no ajuste manual; documentos preservados.")
finally:
    if server:server.should_exit=True;worker.join(timeout=10)
    case.tearDown();case.doCleanups()
