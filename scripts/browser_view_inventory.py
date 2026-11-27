"""Inventory the authorized workspace entries on a disposable loopback preview."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts' / 'ux-inventory'
SHARED_VIEWS = {
    'masters', 'local-parties', 'histories', 'catalogs', 'settings', 'audit',
    'fiscal-reports', 'reports', 'financial-reports', 'accounting-imports', 'title-imports',
}


def sidebar_checks(page, navigation, output=OUT):
    sidebar = page.locator('.sidebar')
    full_width = sidebar.bounding_box()['width']
    page.get_by_role('button', name='Recolher menu lateral').click()
    expand = page.get_by_role('button', name='Expandir menu lateral')
    expect(expand).to_have_attribute('aria-expanded', 'false')
    assert sidebar.bounding_box()['width'] < full_width / 2
    group = navigation.locator('summary[data-group="integrations"]')
    group.focus()
    group.press('Enter')
    nfstock = navigation.get_by_role('button', name='NF-Stock', exact=True)
    expect(nfstock).to_be_visible()
    page.keyboard.press('Escape')
    expect(nfstock).to_be_hidden()
    expect(group).to_be_focused()
    group.click()
    nfstock.click()
    expect(page.get_by_role('heading', name='Conexão da empresa')).to_be_visible()
    expect(nfstock).to_be_hidden()
    page.screenshot(path=output / 'menu-recolhido.png', animations='disabled')
    page.reload()
    expect(expand).to_be_visible()
    expand.click()
    if group.locator('..').get_attribute('open') is None:
        group.click()
    nfstock.click()
    for label in ('Parâmetros da empresa', 'Parâmetros do escritório'):
        page.get_by_role('button', name=label).click()
        modal = page.get_by_role('dialog', name=label)
        expect(modal).to_be_visible()
        expect(modal.get_by_role('button', name='Salvar parâmetros' if label.endswith('escritório') else 'Salvar vínculo')).to_be_visible()
        if label.endswith('escritório'):
            page.screenshot(path=output / 'nfstock-parametros.png', animations='disabled')
        page.keyboard.press('Escape')
        expect(modal).to_have_count(0)
    tabs = page.get_by_role('tablist', name='NF-Stock')
    tabs.get_by_role('tab', name='Histórico').click()
    expect(page.get_by_role('heading', name='Histórico recente')).to_be_visible()
    tabs.get_by_role('tab', name='Pendências').click()
    expect(page.get_by_role('heading', name='Protocolos para revisar')).to_be_visible()
    tabs.get_by_role('tab', name='Sincronização').click()
    page.screenshot(path=output / 'menu-expandido.png', animations='disabled')


def inspect(page, navigation, entry, mobile):
    if mobile:
        page.get_by_role('button', name='Abrir navegação').click()
    button = navigation.locator(f'button[data-view="{entry}"]')
    group = button.locator('xpath=ancestor::details')
    if group.count() and group.get_attribute('open') is None:
        group.locator('summary').click()
    label = button.inner_text().strip()
    button.click()
    pane = page.locator('main')
    expect(pane).to_have_attribute('aria-labelledby', 'workspace-tab-' + entry)
    heading = pane.locator('h1,h2,h3').first
    expect(heading).to_be_visible()
    if entry in SHARED_VIEWS:
        expect(pane.get_by_role('heading', level=1)).to_have_text(label)
    if entry in ('catalogs', 'audit'):
        expect(pane.get_by_text('regras em rascunho', exact=True)).to_have_count(0)
    page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
    if mobile and entry == 'nfstock':
        page.screenshot(path=OUT / 'nfstock-celular.png', animations='disabled')
    return dict(title=heading.inner_text(), overflow=pane.evaluate('el => el.scrollWidth - el.clientWidth'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    options = parser.parse_args()
    if urlsplit(options.url).hostname not in ('127.0.0.1', 'localhost', '::1'):
        parser.error('Use uma prévia de demonstração local.')
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'views': [], 'errors': []}
    with sync_playwright() as playwright:
        executable = os.environ.get('ESCRITURA_TEST_BROWSER')
        browser = playwright.chromium.launch(**({'executable_path': executable} if executable else {'channel': 'chromium'}))
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 960}, locale='pt-BR')
            page.set_default_timeout(5500)
            page.on('pageerror', lambda error: report['errors'].append(str(error)))
            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(options.url + '/') else route.abort())
            page.goto(options.url)
            page.get_by_role('button', name='Entrar na demonstração').click()
            expect(page.locator('.demo-banner')).to_be_visible()
            nav = page.get_by_role('navigation', name='Navegação principal')
            sidebar_checks(page, nav)
            entries = nav.locator('button[data-view]').evaluate_all('(buttons) => buttons.map(b => b.dataset.view)')
            assert len(set(entries)) == len(entries) > 1
            for width in (1440, 390):
                page.set_viewport_size({'width': width, 'height': 900})
                for entry in entries:
                    try:
                        values = inspect(page, nav, entry, width == 390)
                        report['views'].append(dict(view=entry, width=width, **values))
                        if values['overflow'] > 1:
                            report['errors'].append(f'{entry} em {width} px excedeu a largura em {values["overflow"]} px.')
                    except Exception as error:
                        report['errors'].append(f'{entry} em {width} px: {error}')
            assert not report['errors'], report['errors']
            print(f'{len(entries)} entradas do menu em desktop e celular, recolhimento, persistência e NF-Stock conferidos.')
        finally:
            (OUT / 'inventory.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
            browser.close()


if __name__ == '__main__':
    main()
