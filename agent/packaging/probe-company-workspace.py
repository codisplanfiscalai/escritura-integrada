"""Interface compilada em Chromium, com IPC Tauri sintético e duas empresas descartáveis."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import threading

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "artifacts" / "sincronizador"
IPC = """
sessionStorage.setItem("escritura-sync:session", "sessao-de-teste");
const companies = [
  {id:1,nome:'Empresa Alfa de Teste',documento:'11222333000181',ativo:1},
  {id:2,nome:'Empresa Beta de Teste',documento:'11222333000262',ativo:1}
];
const user = {id:1,login:'operador',nome:'Operador de teste',ativo:true,master_user:true,
  senha_provisoria:false,permission_keys:[],company_ids:[1,2],company_names:companies.map(c => c.nome)};
const config = {company:45,est:companies[0].documento,url:'https://fixture.invalid/integrations/v1/sync',dirs:[],token:''};
const file = {id:'1'.repeat(64),name:'servico.xml',kind:'NFS-e',path:'api:1',origins:['api:1','webhook:2'],size:225,tries:0,processing:'disponivel',competence:'2026-11',receipt:'protocolo-local',next:0};
let bound = false, running = true;
window.fiscalPeriods = [];
window.receivedCommands = [];
window.__TAURI_INTERNALS__ = {
 metadata:{currentWindow:{label:'main'},currentWebview:{label:'main'}},
 transformCallback(){return 1;}, unregisterCallback(){}, convertFileSrc(x){return x;},
 async invoke(command,args={}) {
   window.receivedCommands.push(command);
   switch(command) {
     case 'auth_restore': return {success:true, session_token:'sessao-de-teste',user};
     case 'auth_bootstrap_status': return {requires_setup:false};
     case 'company_list': return companies;
     case 'company_get': return companies.find(c=>c.id===args.id);
     case 'company_sync_context': {
       const c=companies.find(c=>c.id===args.companyId);
       return {name:c.nome,establishment:c.documento,bound:bound && c.id===1,occupied:bound && c.id!==1,config:bound && c.id===1 ? config : null,recursive:false};
     }
     case 'app_service_stop': running = false; return {installed:true,running,status:'Parado',account:'TESTE\\sync'};
     case 'app_service_start': running = true; return {installed:true,running,status:'Em execução',account:'TESTE\\sync'};
     case 'app_service_status': return {installed:true,running,status:running?'Em execução':'Parado',account:'TESTE\\sync'};
     case 'status': return {heartbeat:1800000000,origins:[{origin:'API local',captured:1,delivered:1,pending:0,errors:0}],
       version:__SYNC_VERSION__,company_name:companies[0].nome, config:bound ? config : null,
       local_analytics:bound, counts:{pending:0,total:1,delivered:1,error:0},files:[file],folders:[],daily:[]};
     case 'verify_binding':
       if(args.companyId!==1 || args.config.token!=='token-fixture') throw 'O CNPJ autorizado pelo token difere do estabelecimento selecionado.';
       return {company_id:45,establishment:config.est,company_name:companies[0].nome};
     case 'configure': if(args.companyId!==1) throw 'Empresa inválida'; bound=true; return;
     case 'list_files': {
       const rows = ['pending','error'].includes(args.filter) ? [] : [file];
       return {files:rows,page:0,total:rows.length};
     }
     case 'fiscal_overview': window.fiscalPeriods.push(args.period); return {counts:{valid:1,review:0,partial:0,pending:0},recent:[file]};
     case 'inspect_file': return {name:args.name || file.name,kind:'NFS-e',size:225,
       structure:{root:'NFSe',namespace:'urn:fixture',version:'1.00',elements:6,groups:{emit:1}},
       xml:'<NFSe xmlns="urn:fixture"><infNFSe><nNFSe>19</nNFSe><emit><CNPJ>11222333000181</CNPJ><xNome>Empresa Alfa de Teste</xNome></emit></infNFSe></NFSe>'};
     case 'local_settings': return {api:true,webhook:false,port:61001,interval:10,extensions:'xml',sources:[]};
     case 'integration_list': case 'integration_logs': return [];
     case 'user_list': case 'profile_list': case 'combo_list': return [];
     case 'internal_api_status': return {running:true,token_required:true,token_configured:true,url:'http://127.0.0.1:61001',docs_url:'http://127.0.0.1:61001/docs',settings:{}};
     case 'internal_api_reference': return '<html><body>API de teste</body></html>';
     case 'local_report': return {rows:[],metrics:[],difference:{ibs:null,cbs:null},excluded:0};
     default: return {};
   }
 }};
"""
class Assets(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    handler = partial(Assets, directory=str(ROOT / "dist"))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=os.getenv("ESCRITURA_TEST_BROWSER"), args=["--no-proxy-server"])
        try:
            page = browser.new_page(viewport={"width":1450,"height":950}, locale="pt-BR",
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/145.0 Safari/537.36")
            page.set_default_timeout(10000)
            page.add_init_script(IPC.replace('__SYNC_VERSION__', json.dumps((ROOT / 'VERSION').read_text().strip())))
            page.route("https://cdn.jsdelivr.net/**", lambda route: route.fulfill(
                content_type="application/javascript", body="window.Scalar={createApiReference(){}}"))
            base = f"http://127.0.0.1:{server.server_port}/#"
            page.goto(base + "/empresas")
            row = page.get_by_role("row").filter(has_text="Empresa Alfa de Teste")
            row.get_by_role("button", name="Configurar", exact=True).click()
            page.get_by_label("URL da API do Escritura").fill("https://fixture.invalid")
            page.get_by_label("Token emitido no cadastro da empresa").fill("token-fixture")
            page.get_by_role("button", name="Verificar e avançar").click()
            page.get_by_role("button", name="Concluir configuração").click()
            expect(page.get_by_text("Vínculo desta instalação", exact=True)).to_be_visible()
            page.get_by_label("Configuração", exact=True).select_option("origens")
            expect(page.get_by_text("Aplicações autorizadas", exact=True)).to_be_visible()
            page.screenshot(path=str(OUT / "empresa-origens.png"))
            page.get_by_role("button",name="Voltar ao cadastro").click()
            page.get_by_role("row").filter(has_text="Empresa Beta de Teste").get_by_role("button",name="Configurar",exact=True).click()
            expect(page.get_by_text("O monitor desta instalação pertence",exact=False)).to_be_visible()
            expect(page.get_by_label("Token emitido no cadastro da empresa")).to_have_count(0)
            page.goto(base + "/sincronizacao")
            expect(page.get_by_role("heading", name="Documentos fiscais", exact=True)).to_be_visible()
            page.get_by_label("Competência fiscal", exact=True).fill("2026-11")
            page.wait_for_function("fiscalPeriods.includes('2026-11')")
            expect(page.get_by_text("servico.xml", exact=True)).to_be_visible()
            page.screenshot(path=str(OUT / "painel-fiscal.png"))
            page.get_by_role("button", name="Conferir", exact=True).click()
            expect(page.get_by_text("Raiz do XML", exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            page.get_by_role("link", name=re.compile("Validados")).click()
            expect(page).to_have_url(re.compile("competencia=2026-11"))
            expect(page).to_have_url(re.compile("situacao=valid"))
            page.goto(base + "/fila?situacao=delivered")
            expect(page).to_have_url(re.compile(r"#/sincronizacao\?"))
            repair = page.get_by_role("button", name=re.compile("Reenvio ou correção"))
            repair.click()
            expect(repair).to_have_attribute("aria-pressed","true")
            expect(page.get_by_text("servico.xml",exact=True)).to_have_count(0)
            page.get_by_role("button",name="Limpar filtros").click()
            expect(page.get_by_text("servico.xml",exact=True)).to_be_visible()
            page.get_by_role("button",name="Detalhes",exact=True).click()
            expect(page.get_by_text("Raiz do XML",exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            page.get_by_role("button",name="Prévia de arquivos",exact=True).click()
            page.locator('input[type=file]').set_input_files({"name":"nota.xml","mimeType":"text/xml","buffer":b"<NFSe/>"})
            expect(page.get_by_text("Raiz do XML",exact=True)).to_be_visible()
            page.get_by_role("button", name="XML original", exact=True).click()
            expect(page.locator(".sync-print-doc pre")).to_contain_text("nNFSe")
            page.screenshot(path=str(OUT / "previa-xml.png"))
            assert page.evaluate("receivedCommands.includes('inspect_file') && !receivedCommands.includes('control')")
            page.goto(base + "/documentos")
            expect(page.get_by_role("heading",name="Documentos",exact=True)).to_be_visible()
            expect(page.get_by_role("row").filter(has_text="servico.xml")).to_contain_text("api:1 · webhook:2")
            page.screenshot(path=str(OUT / "documentos-origens.png"))
            page.goto(base + "/configuracoes?configurar=origens")
            expect(page.get_by_label("Configuração",exact=True)).to_have_value("origens")
            page.goto(base + "/servico-windows")
            expect(page.get_by_role("heading",name="Serviço Windows",exact=True)).to_be_visible()
            expect(page.get_by_text("Em execução",exact=True)).to_be_visible()
            page.get_by_role("button",name="Parar",exact=True).click()
            expect(page.get_by_text("Parado",exact=True)).to_be_visible()
            page.get_by_role("button",name="Iniciar",exact=True).click()
            expect(page.get_by_text("Em execução",exact=True)).to_be_visible()
            page.screenshot(path=str(OUT / "servico-windows-simulado.png"))
            page.goto(base + "/")
            expect(page.get_by_role("heading",name="Capturas por origem",exact=True)).to_be_visible()
            expect(page.get_by_text("API local",exact=True)).to_be_visible()
            for path in ("produtos","fornecedores","clientes","centros-custo","departamentos"):
                page.goto(base + "/" + path)
                expect(page).to_have_url(base + "/")
            page.goto(base + "/diagnostico")
            expect(page.get_by_role("heading",name="Diagnósticos",exact=True)).to_be_visible()
            for path, label in (("usuarios","Cadastro de usuários"),("perfis","Perfis de acesso")):
                page.goto(base + "/" + path)
                expect(page.get_by_role("heading", name=label, exact=True)).to_be_visible()
            page.goto(base + "/documentacao/scalar")
            expect(page.locator("iframe")).to_have_attribute("srcdoc", re.compile("API de teste"))
            assert "token=" not in page.locator(".scalar-toolbar").inner_text()
            page.goto(base + "/conexao")
            expect(page.get_by_text("Selecione Configurar",exact=False)).to_be_visible()
            print("Chromium: cadastro e vínculo, isolamento por empresa, origens, XML, redirecionamentos, diagnóstico e cadastros ocultos.")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
