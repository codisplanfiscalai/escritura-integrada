"""Synthetic end-to-end proof: a partial suggestion opens an editable rateio."""
import base64, os, sys, tempfile, subprocess, time, urllib.request
from datetime import date
from playwright.sync_api import sync_playwright, expect

url='http://127.0.0.1:55473'
year=str(date.today().year)
period=year+'-11'
with tempfile.TemporaryDirectory() as folder:
    env=dict(os.environ,ESCRITURA_DATA_DIR=folder,ESCRITURA_RECEPTION_VAULT_DIR=folder+'/vault',ESCRITURA_DEMO='1')
    with open('/tmp/bank2222-server.log','w') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','app.api:app','--host','127.0.0.1','--port','55473'],env=env,stdout=log,stderr=log)
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(url+'/api/health',timeout=1).close(); break
                except OSError: time.sleep(.25)
            else: raise RuntimeError('App sintético indisponível')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ['ESCRITURA_TEST_BROWSER'],headless=True)
                page=browser.new_page(viewport={'width':1440,'height':960})
                page.set_default_timeout(9000)
                errors=[]
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.goto(url)
                page.get_by_role('button',name='Entrar na demonstração').click()
                expect(page.get_by_role('heading',name='Visão geral',exact=True)).to_be_visible()
                def get(path):
                    r=page.request.get(url+'/api'+path); assert r.ok,r.text(); return r.json()
                csrf=get('/session')['csrf_token']
                def post(path,data):
                    r=page.request.post(url+'/api'+path,data=data,headers={'X-CSRF-Token':csrf})
                    assert r.ok,r.text()
                    return r.json()
                cid=post('/companies',{'code':'SYN-RATEIO','name':'Rateio exclusivamente sintético','tax_id':'TEST0001000120','regime':'outros','state':'BA','create_default_accounts':True})['id']
                root=f'/companies/{cid}'
                post('/context',{'company_id':cid,'period':period,'module':'financial'})
                for name,amount in [('Parcela A','40.00'),('Parcela B','60.00'),('Título integral','100.00')]:
                    post(root+'/titles',{'kind':'payable','description':name,'partner_name':'Fornecedor fictício','issue_date':period+'-06','due_date':period+'-10','amount':amount})
                raw=f'data;valor;historico;documento\n06/11/{year};-100,00;Extrato ficticio;TEST1\n'.encode()
                preview=post(root+'/imports/preview',{'filename':'bank.csv','content_base64':base64.b64encode(raw).decode(),'period':period,'options':{'date_format':'DMY','delimiter':';','decimal_separator':','}})
                post(root+f"/imports/{preview['id']}/confirm",{'preview_hash':preview['preview_hash'],'bank_account':'Banco fictício'})
                page.reload()
                b=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name='Conciliação financeira',exact=True,include_hidden=True)
                group=b.locator('xpath=ancestor::details')
                if group.count() and group.get_attribute('open') is None: group.locator('summary').click()
                b.click()
                def candidate(name):
                    return page.locator('article.reconcile-candidate').filter(has_text=name)
                expect(candidate('Título integral').get_by_role('button',name='Conferir vínculo')).to_be_visible()
                for name,expected in [('Parcela A','40,00'),('Parcela B','60,00')]:
                    candidate(name).get_by_role('button',name='Conferir rateio').click()
                    d=page.get_by_role('dialog',name='Conciliar por rateio',exact=True)
                    expect(d.get_by_label('Valor do vínculo (R$)')).to_have_value(expected)
                    assert name in d.locator('select option:checked').inner_text()
                    expect(d.get_by_role('checkbox')).not_to_be_checked()
                    d.get_by_label('Justificativa').fill('Conferência exclusivamente sintética')
                    d.get_by_role('button',name='Confirmar vínculos').click()
                    expect(d).to_have_count(0)
                    if name=='Parcela A':
                        expect(page.get_by_role('button',name='Escolher outro título')).to_have_count(0)
                bank=get(root+'/banks?period='+period)[0]
                assert bank['reconciled'] and not bank['remaining_cents']
                assert [a['amount_cents'] for a in bank['allocations']]==[4000,6000]
                assert sum(t['balance_cents'] for t in get(root+'/titles'))==20000
                assert get(root+'/journals')==[] and not errors, errors
                print('Chromium',browser.version,'OK: 100=40+60; nenhuma baixa ou lançamento.')
        finally:
            process.terminate(); process.wait(timeout=15)
