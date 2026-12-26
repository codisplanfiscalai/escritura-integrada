"""Browser regression for consulting declared incoming payments as a reader."""
from datetime import date
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from xml.etree.ElementTree import fromstring
from app.importers import _xml_snapshot
from playwright.sync_api import expect, sync_playwright

period=f'{date.today().year}-11'
with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
    sock.close()
    url=f'http://127.0.0.1:{port}'
    env=dict(os.environ,ESCRITURA_DATA_DIR=folder,ESCRITURA_RECEPTION_VAULT_DIR=folder+'/vault')
    with open('/tmp/incoming-payments-browser-server.log','w') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','app.api:app','--host','127.0.0.1','--port',str(port)],env=env,stdout=log,stderr=log)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(url+'/api/health',timeout=1).close(); break
                except OSError: time.sleep(.2)
            else: raise RuntimeError('Servidor sintético indisponível')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ['ESCRITURA_TEST_BROWSER'],headless=True)
                admin=browser.new_context().request
                def request(api,path,data=None,code=200,csrf=''):
                    r=api.get(url+'/api'+path) if data is None else api.post(url+'/api'+path,data=data,headers={'X-CSRF-Token':csrf})
                    assert r.status==code,(path,r.status,r.text())
                    return r.json()
                password='Synthetic-password-456!'
                token=request(admin,'/setup',{'username':'synthetic-admin','password':password})['csrf_token']
                def post(path,data,code=200):
                    return request(admin,path,data,code,token)
                cid=post('/companies',{'code':'SYN-PAY','name':'Somente dados sintéticos','tax_id':'TEST0001000120','regime':'outros','state':'BA','create_default_accounts':True},201)['id']
                ctx={'company_id':cid,'module':'fiscal','period':period}
                post('/context',ctx)
                root=f'/companies/{cid}'
                declared=_xml_snapshot(fromstring(
                    '<infNFe><pag><detPag><indPag>0</indPag><tPag>01</tPag><vPag>25.00</vPag></detPag>'
                    '<detPag><indPag>1</indPag><tPag>15</tPag><vPag>50.00</vPag></detPag>'
                    '<detPag><tPag>03</tPag><vPag>25.00</vPag></detPag></pag></infNFe>'))
                doc=post(root+'/documents',{'direction':'incoming','number':'PAG-TESTE','series':'1','model':'55',
                    'issue_date':period+'-05','posting_date':period+'-06','partner_name':'Fornecedor fictício',
                    'cfop':'1102','total':'100.00','declared_document_fields':declared},201)
                doc=post(root+f"/documents/{doc['id']}/book",{'version':doc['version'],'reason':'Fixture sintética'})['document']
                permissions=[{'company_id':cid,'routine':routine,'action':'read','effect':'allow'}
                             for routine in ['fiscal.documents','accounting.accounts']]
                post('/users',{'username':'synthetic-reader','password':password,'role':'custom','company_ids':[cid],'permissions':permissions},201)
                page=browser.new_page(viewport={'width':1440,'height':1000})
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                reader=page.request
                key=request(reader,'/login',{'username':'synthetic-reader','password':password})['csrf_token']
                request(reader,'/context',ctx,csrf=key)
                before=[request(admin,root+suffix) for suffix in ['/documents','/journals','/titles']]
                page.goto(url)
                nav=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name='Integração Contábil',exact=True,include_hidden=True)
                group=nav.locator('xpath=ancestor::details')
                if group.count() and group.get_attribute('open') is None: group.locator('summary').click()
                nav.click()
                page.get_by_label('Sentido da integração').select_option('incoming')
                checkbox=page.get_by_role('checkbox',name=__import__('re').compile('(?:Consultar|Contabilizar) nota PAG-TESTE'))
                expect(checkbox).to_be_enabled(timeout=6000);checkbox.check()
                page.get_by_role('tab',name='Contabilizar',exact=True).click()
                lookup=page.get_by_role('button',name='Consultar pagamentos das entradas')
                lookup.click()
                region=page.get_by_role('region',name='Pagamentos declarados nas entradas')
                for label in ('À vista no XML','A prazo no XML','Condição não declarada'):
                    expect(region.get_by_text(label,exact=False)).to_be_visible(timeout=6000)
                expect(page.get_by_role('button',name='Gerar lançamentos da seleção')).to_be_disabled()
                request(reader,root+'/fiscal-purchases-accounting/generate',{'entries':[{'document_id':doc['id'],'version':doc['version']}]},403,key)
                page.get_by_role('tab',name='Notas e seleção',exact=True).click()
                checkbox.uncheck()
                page.get_by_role('tab',name='Contabilizar',exact=True).click()
                expect(lookup).to_be_disabled()
                expect(region.get_by_text('À vista no XML',exact=False)).to_have_count(0)
                assert before==[request(admin,root+suffix) for suffix in ['/documents','/journals','/titles']]
                assert not errors,errors
                print('Chromium',browser.version,'OK: consulta de entradas sem permissão de gerar, sem escrita ou saldo alterado.')
        finally:
            server.terminate();server.wait(timeout=15)
