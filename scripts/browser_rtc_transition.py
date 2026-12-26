"""Synthetic browser acceptance of the RTC bimestre; never production."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import expect, sync_playwright

OUT=Path(os.environ.get('ESCRITURA_RTC_BROWSER_ARTIFACTS','artifacts/browser-rtc-transition'))
OUT.mkdir(parents=True,exist_ok=True)
period='2027-01'
with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]; sock.close()
    url=f'http://127.0.0.1:{port}'
    env=dict(os.environ,ESCRITURA_DATA_DIR=folder,ESCRITURA_RECEPTION_VAULT_DIR=folder+'/vault',ESCRITURA_DEMO='1')
    with (OUT/'browser-server.log').open('w') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','app.api:app','--host','127.0.0.1','--port',str(port)],env=env,stdout=log,stderr=log)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(url+'/api/health',timeout=1).close();break
                except OSError:time.sleep(.2)
            else:raise RuntimeError('Servidor sintético indisponível')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ['ESCRITURA_TEST_BROWSER'],headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(10000)
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(url);page.get_by_role('button',name='Entrar na demonstração').click()
                expect(page.get_by_role('heading',name='Visão geral',exact=True)).to_be_visible()
                token=page.request.get(url+'/api/session').json()['csrf_token']
                def post(path,body,expected=None):
                    r=page.request.post(url+'/api'+path,data=body,headers={'X-CSRF-Token':token})
                    assert r.status==expected if expected else r.ok,(path,r.status,r.text())
                    return r.json()
                def get(path):
                    r=page.request.get(url+'/api'+path);assert r.ok,(path,r.status,r.text());return r.json()
                cid=post('/companies',{'code':'SYN-RTC','name':'Empresa sintética RTC','tax_id':'TEST0001000120','regime':'outros','state':'BA'})['id']
                root=f'/companies/{cid}'
                post('/context',{'company_id':cid,'module':'fiscal','period':'2026-11'})
                post(root+'/exercises',{'module':'fiscal','year':2027},201)
                post('/context',{'company_id':cid,'module':'fiscal','period':period})
                doc=post(root+'/documents',{'direction':'outgoing','number':'RTC-TEST','model':'55','series':'1','issue_date':period+'-05','posting_date':period+'-05','partner_name':'Cliente sintético','cfop':'5102','total':'1000.00','taxes':{'IBSCBS.vBCIBSCBS':'1000.00'}},201)
                doc=post(root+f"/documents/{doc['id']}/review",{'version':doc['version'],'reason':'Base sintética'})
                post(root+f"/documents/{doc['id']}/book",{'version':doc['version'],'reason':'Base sintética','idempotency_key':'book','generate_titles':False,'lines':[]})
                post(root+'/rules',{'name':'CBS teste 10,40%','tax':'CBS','rate':'10.40','valid_from':period+'-01','status':'validated','source':'Fonte sintética','responsible':'Teste','direction':'outgoing'},201)
                page.reload()
                def navigate(name):
                    nav=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name=name,exact=True,include_hidden=True)
                    group=nav.locator('xpath=ancestor::details')
                    expect(nav).to_be_attached()
                    if group.count() and group.get_attribute('open') is None:group.locator('summary').click()
                    nav.click()
                navigate('Apurações e ajustes')
                panel=page.locator('.assessments-view')
                panel.get_by_label('Competência da apuração').select_option(period)
                panel.get_by_label('Tributo da pré-apuração').select_option('cbs')
                expect(panel.get_by_text('Janeiro e fevereiro de 2027:',exact=False)).to_be_visible()
                panel.get_by_role('button',name='Preparar apuração',exact=True).click()
                dlg=page.get_by_role('dialog',name='Preparar apuração',exact=True)
                dlg.get_by_label('Fundamentação / fonte normativa *').fill('Cenário sintético de teste')
                dlg.get_by_label('Responsável pela conferência *').fill('Teste')
                dlg.get_by_label('Natureza comum').select_option('debit')
                dlg.get_by_label('Fundamento comum').fill('Base conferida')
                dlg.get_by_role('button',name='Aplicar às bases selecionadas').click()
                expect(dlg.get_by_label('Base conferida (R$)')).to_have_value('1000,00')
                dlg.get_by_role('button',name='Conferir cálculo').click()
                prev=dlg.get_by_label('Prévia do cálculo')
                expect(prev).to_contain_text('R$ 104,00')
                expect(prev).to_contain_text('Exigível e transportável: R$ 0,00')
                assert get(root+f'/assessments?period={period}')==[]
                prev.scroll_into_view_if_needed();page.screenshot(path=str(OUT/'preview.png'),animations='disabled')
                dlg.get_by_role('button',name='Salvar memória conferida').click()
                detail=page.get_by_role('dialog',name='Memória de cálculo')
                expect(detail).to_contain_text('Sem saldo exigível ou transportável')
                detail.get_by_role('button',name='Fechar',exact=True).click()
                expect(panel.get_by_role('button',name='Finalizar',exact=True)).to_have_count(0)
                memory=get(root+f'/assessments?period={period}')[0]
                assert memory['snapshot']['rtc_transition']['simulated_payable_cents']==10400
                assert memory['snapshot']['payable_cents']==0 and memory['eligible_for_finalization'] is False
                assert get(root+f'/tax-ledgers?period={period}')==[]
                navigate('Apuração assistida')
                rtc=page.locator('.rtc')
                rtc.get_by_label('Competência',exact=True).fill(period)
                expect(rtc.get_by_text('BETA utiliza documentos reais',exact=False)).to_be_visible()
                expect(rtc.get_by_label('Ambiente').locator('option[value="beta-producao"]')).to_have_text('BETA · documentos reais (teste)')
                rtc.get_by_label('Ambiente').select_option('piloto-producao-restrita')
                expect(rtc.get_by_label('Ambiente').locator('option:checked')).to_have_text('PILOTO · documentos simulados')
                rtc.get_by_role('tab',name='Escrituração',exact=True).click()
                row=rtc.locator('.rtc-flow-row').filter(has_text='CBS')
                expect(row).to_contain_text('Memória de teste')
                expect(row).to_contain_text('Somente teste, sem saldo exigível ou transportável.')
                expect(row.get_by_text('Débitos (teste)',exact=True)).to_be_visible()
                page.screenshot(path=str(OUT/'assisted.png'),animations='disabled')
                assert get(root+'/titles')==[] and get(root+'/journals')==[] and not errors,errors
                print('Chromium',browser.version,'OK: memória CBS R$104 simulada, exigível zero; BETA e PILOTO distintos, nenhuma finalização, título ou lançamento.')
        finally:
            server.terminate();server.wait(timeout=15)
