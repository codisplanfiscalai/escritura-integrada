"""Exercise the assisted dashboard against local, synthetic fiscal positions."""
import argparse
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
from urllib.parse import urlsplit
from unittest.mock import patch

import uvicorn
from playwright.sync_api import expect, sync_playwright

from scripts.assisted_visual_review import check_visual_review
from tests.fixtures.assisted_v2 import FIRST, PERIOD, seed_assisted_v2

OUT = Path("artifacts/browser-assisted-v2")


def open_view(page, url, *, authenticated=False):
    if not authenticated:
        page.goto(url)
        page.get_by_role("button", name="Entrar na demonstração").click()
    navigation = page.get_by_role("navigation", name="Navegação principal")
    entry = navigation.get_by_role("button", name="Apuração assistida", exact=True, include_hidden=True)
    group = entry.locator("xpath=ancestor::details")
    expect(entry).to_be_attached()
    if group.get_attribute("open") is None:
        group.locator("summary").click()
    entry.click()
    page.get_by_label("Competência", exact=True).fill(PERIOD)


def capture(page, name):
    assert page.locator(".main-content").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    page.screenshot(path=OUT / (name + ".png"), animations="disabled")


def check_before(page):
    expect(page.get_by_text("61 registros", exact=True)).to_be_visible()
    capture(page, "antes-desktop")
    page.get_by_role("button", name="4108", exact=True).click()
    expect(page.get_by_role("dialog", name="Histórico do documento")).to_be_visible()
    expect(page.get_by_role("link", name="Baixar original").first).to_be_visible()
    capture(page, "antes-detalhe-desktop")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 980})
    capture(page, "antes-celular")


def check_after(page, other_company):
    guide = page.get_by_role("tablist", name="Apuração assistida")
    overview = guide.get_by_role("tab", name="Visão geral")
    conference = guide.get_by_role("tab", name="Conferência")
    panel = page.locator(".rtc")
    priorities = panel.get_by_role("heading", name="Prioridades de conferência").locator("..")
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_be_visible()
    expect(priorities.get_by_role("button", name="4072", exact=True)).to_be_visible()
    expect(panel.get_by_text("R$ 0,00", exact=True)).to_be_visible()
    expect(panel.get_by_text("Sem retorno", exact=True)).to_have_count(2)
    expect(panel.get_by_text("Saldo devedor observado", exact=True).locator("..").get_by_text("—", exact=True)).to_be_visible()
    capture(page, "depois-visao-geral-desktop")

    page.get_by_text("Ações da apuração", exact=True).press("Enter")
    page.get_by_role("button", name="Consultar CBS", exact=True).click()
    expect(page.get_by_role("dialog", name="Solicitar consulta à Receita")).to_be_visible()
    page.keyboard.press("Escape")

    segment = panel.get_by_role("button", name="Recebidas · Aguardando CBS · 56", exact=True)
    segment.press("Enter")
    expect(conference).to_have_attribute("aria-selected", "true")
    expect(panel.get_by_label("Direção", exact=True)).to_have_value("recebido")
    expect(panel.get_by_label("Situação da conferência")).to_have_value("Aguardando CBS")
    expect(panel.get_by_text("56 registros", exact=True)).to_be_visible()
    expect(panel.locator(".rtc-grid tbody tr")).to_have_count(50)
    panel.get_by_role("button", name="Próxima", exact=True).click()
    expect(panel.locator(".rtc-grid tbody tr")).to_have_count(6)
    expect(panel.get_by_text("Página 2 de 2")).to_be_visible()
    panel.get_by_role("button", name="Limpar filtros", exact=True).click()
    expect(panel.get_by_text("61 registros", exact=True)).to_be_visible()

    first = panel.get_by_role("button", name="4108", exact=True)
    first.press("Enter")
    detail = panel.get_by_role("complementary", name="Documento 4108")
    expect(detail.get_by_role("heading", name="Documento 4108")).to_be_focused()
    expect(detail.get_by_text("R$ 47,62", exact=True)).to_be_visible()
    expect(detail.get_by_text("Não comparado", exact=True)).to_be_visible()
    expect(detail.get_by_text(re.compile(r"^-R\$\s*2,00$"))).to_be_visible()
    expect(detail.get_by_role("link", name="Baixar original").first).to_be_visible()
    expect(panel.get_by_role("region", name="Valores fiscais por documento").get_by_text("Cancelamento recebido", exact=True)).to_be_visible()
    capture(page, "depois-conferencia-desktop")
    panel.get_by_label("Situação da conferência").select_option("Diferença de valor")
    expect(panel.get_by_text("2 registros", exact=True)).to_be_visible()
    panel.get_by_role("button", name="4072", exact=True).click()
    expect(panel.get_by_role("complementary", name="Documento 4072").get_by_text("R$ 36,80", exact=True)).to_be_visible()
    expect(panel.get_by_label("Situação da conferência")).to_have_value("Diferença de valor")
    first.click()
    expect(detail.get_by_role("heading", name="Documento 4108")).to_be_focused()
    page.keyboard.press("Escape")
    expect(first).to_be_focused()
    panel.get_by_role("button", name="Limpar filtros").click()

    panel.get_by_role("button", name="Tabela detalhada").click()
    expect(panel.get_by_role("columnheader", name="Débito no retorno")).to_be_visible()
    panel.get_by_role("searchbox", name="Documento").fill("inexistente")
    expect(panel.get_by_text("Nenhum documento para os filtros selecionados.")).to_be_visible()
    panel.get_by_role("button", name="Limpar filtros").click()
    panel.get_by_role("button", name="Tabela compacta").click()

    page.get_by_label("Origem dos documentos", exact=True).select_option("adn")
    expect(panel.get_by_text("59 registros", exact=True)).to_be_visible()
    conference.press("Home")
    expect(overview).to_be_focused()
    expect(page.get_by_label("Origem dos documentos", exact=True)).to_have_value("adn")
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_be_visible()
    priorities.get_by_role("button", name="4108", exact=True).click()
    expect(detail.get_by_role("heading", name="Documento 4108")).to_be_visible()
    expect(panel.get_by_role("searchbox", name="Documento")).to_have_value(FIRST)
    detail.get_by_role("button", name="Fechar detalhe").click()
    expect(first).to_be_focused()

    page.get_by_label("Origem dos documentos", exact=True).select_option("all")
    overview.click()
    page.get_by_label("Ambiente", exact=True).select_option("piloto-producao-restrita")
    expect(priorities.get_by_role("button", name="9001", exact=True)).to_be_visible()
    expect(panel.get_by_text("Sem base comparável", exact=True)).to_have_count(2)
    page.get_by_label("Ambiente", exact=True).select_option("beta-producao")
    page.get_by_label("EMPRESA ATIVA", exact=True).select_option(str(other_company))
    expect(priorities.get_by_role("button", name="8001", exact=True)).to_be_visible()
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_have_count(0)
    page.get_by_label("EMPRESA ATIVA", exact=True).select_option(index=1)
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_be_visible()

    loading_seen = []

    def fail(route):
        loading_seen.append(panel.get_by_text("Carregando visão geral…", exact=True).is_visible())
        route.fulfill(status=503, json={"detail": "Falha de leitura simulada."})

    endpoint = "**/api/companies/*/assisted?*"
    page.route(endpoint, fail)
    page.get_by_label("Posições fiscais", exact=True).select_option("all")
    expect(panel.get_by_role("alert")).to_contain_text("Falha de leitura simulada")
    page.unroute(endpoint, fail)
    assert any(loading_seen)
    panel.get_by_role("button", name="Tentar novamente").click()
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_be_visible()
    page.get_by_label("Posições fiscais", exact=True).select_option("api")
    page.get_by_label("Competência", exact=True).fill("2026-10")
    expect(panel.get_by_text("Nenhuma posição prioritária neste recorte.")).to_be_visible()
    page.get_by_label("Competência", exact=True).fill(PERIOD)
    expect(priorities.get_by_role("button", name="4108", exact=True)).to_be_visible()

    page.set_viewport_size({"width": 390, "height": 980})
    panel.locator(".view-heading").scroll_into_view_if_needed()
    capture(page, "depois-visao-geral-celular")
    priorities.get_by_role("button", name="4108", exact=True).click()
    expect(detail.get_by_role("link", name="Baixar original").first).to_be_visible()
    capture(page, "depois-conferencia-celular")
    expect(panel.get_by_role("searchbox", name="Documento")).to_be_hidden()
    detail.get_by_role("button", name="Voltar à lista").press("Enter")
    expect(panel.get_by_role("searchbox", name="Documento")).to_have_value(FIRST)
    expect(first).to_be_focused()
    panel.get_by_role("button", name="Tabela detalhada").click()
    capture(page, "depois-tabela-detalhada-celular")
    assert panel.locator(".rtc-grid").evaluate("el => el.scrollWidth > el.clientWidth")


def main():
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--baseline", type=Path)
    options = arguments.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="escritura-assisted-v2-") as directory, socket.socket() as listener:
        with patch.dict(os.environ, {"ESCRITURA_DATA_DIR": directory, "ESCRITURA_DATABASE_BACKEND": "sqlite", "ESCRITURA_DEMO": "1"}):
            from app.api import create_app
            app = create_app(data_dir=directory, demo=True)
        with app.state.db.transaction() as conn:
            first, other = [row["id"] for row in conn.execute("SELECT id FROM companies ORDER BY code")]
            seed_assisted_v2(conn, first, other)
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(80):
                if server.started:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Servidor local indisponível.")
            with sync_playwright() as pw:
                executable = os.getenv("ESCRITURA_TEST_BROWSER")
                config = {"executable_path": executable} if executable else {"channel": "chromium"}
                browser = pw.chromium.launch(headless=True, **config)
                context = browser.new_context(viewport={"width": 1620, "height": 1050}, locale="pt-BR", timezone_id="America/Bahia")
                problems = []

                def local_only(route):
                    request = route.request
                    if not request.url.startswith(url + "/") or ("/assisted" in request.url and request.method != "GET"):
                        problems.append(f"Requisição inesperada: {request.method} {request.url}")
                        return route.abort()
                    path = urlsplit(request.url).path
                    if options.baseline and (path == "/" or path.startswith("/assets/")):
                        return route.fulfill(path=options.baseline / (path.lstrip("/") or "index.html"))
                    route.continue_()

                context.route("**/*", local_only)
                page = context.new_page()
                page.on("pageerror", lambda error: problems.append(str(error)))
                open_view(page, url)
                if options.baseline:
                    check_before(page)
                else:
                    check_after(page, other)
                    check_visual_review(page)
                assert not problems, problems
                browser.close()
        finally:
            server.should_exit = True
            thread.join(5)
    print("Apuração assistida conferida em desktop e celular com evidências fictícias locais.")


if __name__ == "__main__":
    main()
