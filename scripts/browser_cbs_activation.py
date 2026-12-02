"""Fluxo do cadastro da empresa em Chromium com apenas o emissor OAuth simulado."""
import os
import re
from urllib.parse import urlsplit


def demo_app():
    if os.environ.get("ESCRITURA_DEMO") != "1":
        raise RuntimeError("A fixture CBS exige uma instalação de demonstração.")
    from app import assisted_activation
    from app.api import app
    from app.core import DomainError

    def authenticate(profile):
        if (profile["client_id"], profile["client_secret"]) != ("cliente-demo", "segredo-demo"):
            raise DomainError("Credencial fictícia recusada.", 502, "remote_401")
        return {"Authorization": "Bearer demonstracao"}

    assisted_activation.token = authenticate
    return app


def exercise(page, check, shot):
    from playwright.sync_api import expect

    dialog = page.get_by_role("dialog")
    dialog.get_by_role("tab", name="Reforma tributária").click()
    cbs = dialog.get_by_role("button", name="Habilitar CBS", exact=True)
    expect(dialog.get_by_role("combobox", name=re.compile(r"^Serviço"))).to_have_value("CBS")
    dialog.get_by_role("combobox", name=re.compile(r"^Ambiente")).select_option("piloto-producao-restrita")
    expect(cbs).to_be_enabled()
    expect(dialog.get_by_label("URL da API", exact=True)).to_be_hidden()
    expect(dialog.get_by_role("link", name="Gerar credencial na Receita")).to_have_attribute(
        "href", "https://servicos.receitafederal.gov.br/")
    shot("cbs-habilitar-1440.png")
    dialog.get_by_label("Client ID", exact=True).fill("cliente-demo")
    secret = dialog.get_by_label("Client secret", exact=True)
    secret.fill("invalido")
    holder_choice = dialog.get_by_label("Informar outro titular")
    if holder_choice.count():
        holder_choice.check()
    dialog.get_by_label("CPF ou CNPJ do titular").fill("123.456.789-01")
    cbs.click()
    expect(dialog.get_by_text("A Receita recusou a credencial.", exact=False)).to_be_visible()
    secret.fill("segredo-demo")
    cbs.click()
    pause = dialog.get_by_role("button", name="Pausar consultas")
    expect(pause).to_be_enabled()
    expect(secret).to_have_count(0)
    viewport = page.viewport_size
    try:
        page.set_viewport_size({"width": 390, "height": 844})
        pause.click()
        expect(dialog.get_by_text("Agendamento pausado.", exact=False)).to_be_visible()
        shot("cbs-credencial-cadastrada-390.png")
        with page.expect_request(lambda r: urlsplit(r.url).path.endswith("/assisted/cbs/enable")) as request:
            cbs.click()
        assert set(request.value.post_data_json) == {"version"}
        expect(pause).to_be_enabled()
        expect(dialog.get_by_text("Débitos e créditos a cada 24 horas.", exact=True)).to_be_visible()
    finally:
        page.set_viewport_size(viewport)
    dialog.get_by_role("tab", name="Identificação").click()
    check("CBS em desktop e celular: recusa, credencial de procurador, pausa e reativação com a credencial salva")
