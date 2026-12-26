"""Visual acceptance fixtures for the seven assisted assessment panels."""
import re
from pathlib import Path

from playwright.sync_api import expect

OUTPUT = Path("artifacts/browser-assisted-v2/revisao-visual")


def bind_fixtures(page):
    when = "2026-11-26T12:18:00+00:00"
    previous = "2026-11-25T17:40:00+00:00"
    jobs = [
        dict(id=1, kind="debito", state="erro", ticket="CBS-101", created=when,
             detail="O serviço recusou o arquivo de retorno.", last_return=None),
        dict(id=2, kind="credito", state="concluida", ticket="CBS-102", created=previous,
             detail="", last_return=when),
        dict(id=3, kind="pagamento", state="incerta", ticket=None, created=previous,
             detail="Confirme o tíquete antes de uma nova abertura.", last_return=None),
    ]
    services = [
        dict(kind="debito", last=previous, coverage="Retornos incrementais"),
        dict(kind="credito", last=when, coverage="Primeiro retorno disponível"),
        dict(kind="pagamento", last=None, coverage="Sem retorno"),
        dict(kind="recolhimento", last=None, coverage="Sem retorno"),
    ]

    def panel(route):
        response = route.fetch()
        route.fulfill(response=response, json=response.json() | dict(jobs=jobs, services=services))

    page.route(re.compile(r"/assisted\?"), panel)
    memory = dict(snapshot=dict(debit_cents=124602, credit_cents=40952, payable_cents=83650, carry_credit_cents=0),
                  created_at=when, source="Memória fictícia de conferência", responsible="Operador de teste")
    page.route("**/assessments?*", lambda route: route.fulfill(json=[
        memory | dict(id=42, tax="cbs", stale=True),
        memory | dict(id=41, tax="ibs", stale=False),
        memory | dict(id=40, tax="iss", stale=False),
    ]))
    service = dict(direction="outgoing", target="12345678000195", values=dict(accounting=560000, base=560000, iss=16800, iss_withheld=9600))
    page.route("**/assisted/service-books?*", lambda route: route.fulfill(json=dict(
        rows=[
            service | dict(document_id=1, number="1548", partner="Aurora Serviços", in_totals=True),
            service | dict(document_id=2, number="1547", partner="Horizonte Comercial", in_totals=False,
                           problem="Versão do documento em conferência."),
            service | dict(document_id=3, number="342", direction="incoming", partner="Estúdio Alfa", in_totals=True),
        ],
        totals={direction:service["values"] | dict(documents=1) for direction in ("outgoing", "incoming")},
    )))
    batch = dict(protocol="lote-visual-0308", origin="ERP", env="beta-producao", filename="movimento-novembro.zip",
                 created=when, establishment="Matriz · demonstração", state="erro")
    page.route("**/assisted/inbox?*", lambda route: route.fulfill(json=[
        batch, batch | dict(protocol="lote-visual-0307", origin="Agente", state="disponivel", filename="nf-e-0307.xml"),
    ]))
    page.route("**/assisted/inbox/lote-visual-*", lambda route: route.fulfill(json=batch | dict(
        detail="Um arquivo está sem leiaute reconhecido.",
        files=[
            dict(position=1, filename="servicos-01.xml", layout="NFSe", version="1.01", competence="2026-11",
                 state="disponivel", document_environment="beta-producao", preparation_allowed=True, calculated=None),
            dict(position=2, filename="lancamentos.txt", layout="", state="rejeitado",
                 document_environment=None, preparation_allowed=False,
                 detail="O cabeçalho informado não corresponde a um leiaute cadastrado."),
        ],
    )))
    page.route("**/assisted/parameters", lambda route: route.fulfill(json=dict(
        models=[
            dict(family="Modelo CBS e IBS", revision=2, template_id=1, start_date="2026-01-01", model="55"),
            dict(family="Modelo CBS e IBS", revision=1, template_id=1, start_date="2025-01-01", model="55"),
        ],
        assignments=[dict(family="Modelo CBS e IBS", revision=2, start_date="2026-01-01")],
        layouts=[dict(signature="SERVICOS_ERP", version="1", delimiter=";", columns_json='{"number":"NF","total":"VALOR"}')],
    )))


def check_visual_review(page):
    bind_fixtures(page)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    panel = page.locator(".rtc")
    main = page.locator(".main-content")
    guide = panel.get_by_role("tablist", name="Apuração assistida")

    def pick(which, group=None):
        if group:
            guide.get_by_role("tab", name=group, exact=True).click()
            panel.get_by_role("tablist", name=group, exact=True).get_by_role("tab", name=which, exact=True).click()
        else:
            guide.get_by_role("tab", name=which, exact=True).click()

    def shot(name, suffix="", reset_scroll=True):
        if reset_scroll:
            main.evaluate("area => area.scrollTop = 0")
        assert main.evaluate("area => area.scrollWidth <= area.clientWidth + 1")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.screenshot(path=OUTPUT / f"{name}-{mode}{suffix}.png", animations="disabled")

    for mode, viewport in (("desktop", dict(width=1536, height=1120)), ("celular", dict(width=390, height=1180))):
        page.set_viewport_size(viewport)
        pick("Visão geral")
        expect(panel.get_by_role("heading", name="Conferência por direção")).to_be_visible()
        shot("01-visao-geral")
        pick("Conferência")
        clear = panel.get_by_role("button", name="Limpar filtros")
        if clear.is_visible():
            clear.click()
        expect(panel.get_by_text("61 registros", exact=True)).to_be_visible()
        first = panel.get_by_role("button", name="4108", exact=True)
        expect(first).to_be_visible()
        if mode == "celular":
            shot("02-conferencia", "-lista")
        first.click()
        expect(panel.get_by_role("complementary", name="Documento 4108").get_by_role("link", name="Baixar original").first).to_be_visible()
        expect(panel.get_by_role("searchbox", name="Documento")).to_be_visible(visible=mode == "desktop")
        expect(panel.get_by_label("Competência", exact=True)).to_be_visible(visible=mode == "desktop")
        expect(panel.get_by_role("button", name="Voltar à lista")).to_be_visible(visible=mode == "celular")
        shot("02-conferencia")
        if mode == "celular":
            panel.get_by_role("button", name="Voltar à lista").click()
        else:
            panel.get_by_role("button", name="Fechar detalhe").click()
        expect(first).to_be_focused()
        if mode == "celular":
            row = panel.get_by_role("button", name="5030", exact=True)
            row.scroll_into_view_if_needed()
            grid = panel.locator(".rtc-grid")
            scroll_top = grid.evaluate("list => list.scrollTop")
            row.click()
            panel.get_by_role("button", name="Voltar à lista").click()
            expect(row).to_be_focused()
            assert abs(grid.evaluate("list => list.scrollTop") - scroll_top) <= 1
        pick("Escriturado", "Escrituração")
        expect(panel.get_by_text("Origem alterada · revisar")).to_be_visible()
        panel.get_by_role("button", name="Ver memória").first.click()
        expect(panel.get_by_text("Memória fictícia de conferência")).to_be_visible()
        shot("03-escriturado")
        pick("Serviços e ISS", "Escrituração")
        expect(panel.get_by_text("Versão do documento em conferência.")).to_be_visible()
        panel.get_by_text("Somente pendências", exact=True).click()
        expect(panel.get_by_role("button", name="NFS-e 1548")).to_have_count(0)
        panel.get_by_text("Somente pendências", exact=True).click()
        shot("04-servicos-iss")
        pick("Recepção de integrações", "Integrações")
        panel.get_by_role("button", name=re.compile("^movimento-novembro.zip")).click()
        expect(panel.get_by_text("Um arquivo está sem leiaute reconhecido.")).to_be_visible()
        expect(panel.get_by_role("button", name="Preparar prévia")).to_be_disabled()
        eligible = panel.get_by_role("checkbox", name="servicos-01.xml", exact=True)
        expect(eligible).to_be_enabled()
        expect(panel.get_by_role("checkbox", name="lancamentos.txt", exact=True)).to_be_disabled()
        eligible.check()
        expect(eligible).to_be_checked()
        expect(panel.get_by_role("button", name="Preparar prévia")).to_be_enabled()
        shot("05-recepcao-integracoes")
        if mode == "celular":
            panel.get_by_role("button", name="Preparar prévia").scroll_into_view_if_needed()
            shot("05-recepcao-integracoes", "-lote", reset_scroll=False)
        pick("Sincronização", "Integrações")
        expect(panel.get_by_text("O serviço recusou o arquivo de retorno.")).to_be_visible()
        shot("06-sincronizacao")
        if mode == "celular":
            panel.get_by_text("O serviço recusou o arquivo de retorno.").scroll_into_view_if_needed()
            shot("06-sincronizacao", "-historico", reset_scroll=False)
        panel.get_by_role("button", name="Informar tíquete").click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.keyboard.press("Escape")
        pick("Modelos e leiautes", "Integrações")
        expect(panel.locator(".rtc-picker button[aria-current=true]")).to_contain_text("Vigente")
        shot("07-modelos-leiautes")
        panel.get_by_role("searchbox", name="Pesquisar").fill("SERVICOS_ERP")
        panel.locator(".rtc-picker button").click()
        expect(panel.get_by_role("heading", name="Colunas cadastradas")).to_be_visible()
        panel.get_by_role("button", name="Novo leiaute TXT").click()
        expect(panel.get_by_role("heading", name="Novo leiaute delimitado")).to_be_visible()
        panel.get_by_role("button", name="Voltar à prévia").click()
