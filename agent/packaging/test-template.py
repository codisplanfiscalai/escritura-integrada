"""Compara a distribuição com cada arquivo do ZIP de origem e com seus pontos de entrada."""
from hashlib import sha256
from pathlib import Path
import json
import re
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
archive = root / "template/template-app-tauri-desktop-1.2.0_default.zip"
assert sha256(archive.read_bytes()).hexdigest() == "a11bbcd352f8925618e355b77753039a1501b525d616d9b5f8953c588564ff52"

with ZipFile(archive) as original:
    files = {"/".join(info.filename.split("/")[1:]): original.read(info)
             for info in original.infolist() if not info.is_dir()}
    missing = [name for name in files if not (root / name).is_file()]
    assert not missing, f"Arquivos ausentes do template: {missing}"
    for name in files:
        if name.startswith(("src/layouts/", "src/components/", "src/stores/", "src/print/", "src/core/")) or name in (
            "src/styles.css", "src/services/dialog.ts", "src/pages/PerfilPage.vue",
            "src/pages/UsuarioPage.vue", "src/pages/FirstAccessPage.vue", "src/pages/PrintPreviewPage.vue",
        ):
            expected = files[name].replace(b"Template App", b"Escritura Sync") if name == "src/components/base/BasePage.vue" else files[name]
            if name == "src/layouts/AppLayout.vue":
                expected = expected.replace(b"dedupeTabs(normalized).slice", b"dedupeTabs(normalized.filter(tab => findMenuItemByRoute(tab.route))).slice")
                expected = expected.replace(b' :max="workspaceConfig.maxTabs">', b' :max="workspaceConfig.maxTabs" :exclude="[\'EmpresaPage\', \'SyncPage\']">')
            assert (root / name).read_bytes() == expected, f"Componente original alterado: {name}"
    registry = "src-tauri/src/lib.rs"
    original_commands = set(re.findall(rb"commands::\w+::\w+", files[registry]))
    derived = (root / registry).read_bytes()
    assert original_commands <= set(re.findall(rb"commands::\w+::\w+", derived))
    assert b"desktop::list_files" in derived
    assert b"tauri::Builder" not in (root / "src-tauri/src/sync/desktop.rs").read_bytes()
    pages = re.compile(rb'path:\s*"([^"]*)"')
    current_routes = set(pages.findall((root / "src/router/index.ts").read_bytes()))
    redirected = re.findall(rb'^  "/([^"]+)":', (root / "src/modules/sincronizador/navigation.ts").read_bytes(), re.M)
    assert set(pages.findall(files["src/router/index.ts"])) <= current_routes | set(redirected)
    company = (root / "src/pages/EmpresaPage.vue").read_bytes()
    assert set(re.findall(rb'v-model="form\.(\w+)"', files["src/pages/EmpresaPage.vue"])) <= set(re.findall(rb'v-model="form\.(\w+)"', company))
    for action in (b"listCompanies(", b"saveCompany(", b"deleteCompany(", b"lookupCompanyCnpj(", b"lookupCompanyIe(", b"<AppModal", b"<CompanySettings"):
        assert action in company, action
    equal = sum((root / name).read_bytes() == content for name, content in files.items())

companies = (root / "src-tauri/src/commands/companies.rs").read_text()
assert "company_lookup_cnpj(" in companies and "company_lookup_ie(" in companies
assert "https://" not in companies and "reqwest" not in companies

version = (root / "VERSION").read_text().strip()
assert all(json.loads((root / name).read_text())["version"] == version for name in (
    "package.json", "app.manifest.json", "src/assets/branding/brand.json", "src-tauri/tauri.conf.json", "src-tauri/mobile/mobile.config.json"))
print(f"{len(files)} arquivos do ZIP presentes, {equal} idênticos byte a byte. Layout, componentes, rotas e {len(original_commands)} comandos originais conferidos.")
