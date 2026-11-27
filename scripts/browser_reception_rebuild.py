"""Chromium acceptance for rebuilt resources; no fiscal network or real certificate."""
from pathlib import Path
import json,os,socket,subprocess,sys,tempfile,time,traceback,urllib.request
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/browser-reception-rebuild'

def server(data,port):
    sys.path.insert(0,str(ROOT/'tests'))
    import uvicorn
    from app.api import create_app
    from app.reception_service import ReceptionService
    from app.reception_transport import RemoteReply
    from test_reception_remote import MATRIX,BRANCH,THIRD,FakeCredentials,FakeTransport
    from test_reception import FIXTURE,SUMMARY,response
    from test_reception_adn import page,packet,EVENT
    from test_reception_workspace import nfse
    app=create_app(data,demo=True);core=app.state.core
    with core.db.transaction() as conn:
        ids=[r['id'] for r in conn.execute('SELECT id FROM companies ORDER BY id')]
        for cid,tax_id in zip(ids,[MATRIX,BRANCH]):conn.execute('UPDATE companies SET tax_id=? WHERE id=?',(tax_id,cid))
    token=core.demo_login();uid=core.session(token)['user']['id'];core.logout(token)
    packets=[]
    for i,(issuer,taker) in enumerate([(MATRIX,BRANCH),(THIRD,MATRIX),(MATRIX,MATRIX)],1):
        xml=nfse(issuer,taker).replace(b'<nNFSe>9</nNFSe>',('<nNFSe>'+str(i)+'</nNFSe>').encode())
        xml=xml.replace(b'<infNFSe>',f'<infNFSe Id="NFS{i:050d}">'.encode())
        packets.append(packet(i,xml=xml)|{'ChaveAcesso':'SYNTHETIC-NFSE-'+str(i)})
    event = EVENT.replace(b'<descricao>', f'<infEvento><chNFSe>{1:050d}</chNFSe><tpEvento>101101</tpEvento></infEvento><descricao>'.encode())
    packets.append(packet(4,kind='EVENTO',xml=event)|{'ChaveAcesso':f'{1:050d}'})
    packets.append(packet(5,xml=xml)|{'ChaveAcesso':'SYNTHETIC-NFSE-3'})
    packets.append(packet(6,xml=xml.replace(b'PRESTADOR SINTETICO',b'VERSAO SINTETICA PARA REVISAO'))|{'ChaveAcesso':'SYNTHETIC-NFSE-3'})
    seed=ReceptionService(core,FakeCredentials(),FakeTransport(RemoteReply(200,json.dumps(page(packets)).encode())))
    seed.query(ids[0],{'provider':'nfse_adn','environment':'restricted_production','period':'2026-11','idempotency_key':'synthetic-seed-adn-001'},'synthetic',uid)
    # Synthetic audit-only receipts exercise history beyond the first page.
    from app.core import pack,digest,now
    from app.reception_service import RUN_SCOPE
    with core.db.transaction() as conn:
        for index in range(23):
            result={'provider':'nfse_adn','environment':'restricted_production','period':'2026-11','state':'rejected','entries':[]}
            conn.execute('INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)',(ids[0],RUN_SCOPE,f'synthetic-history-{index:03d}',digest(result),pack(result),now()))
    class Transport:
        def send(self,plan,identity):
            assert identity.tax_id==MATRIX
            if plan['provider']=='nfse_adn':
                from urllib.parse import urlsplit
                cursor=int(urlsplit(plan['url']).path.rsplit('/',1)[-1])
                if cursor<2:
                    return RemoteReply(200,json.dumps(page([packet(cursor+1,xml=nfse(MATRIX,BRANCH))],environment='PRODUCAO')).encode())
                return RemoteReply(404,json.dumps({'StatusProcessamento':'NENHUM_DOCUMENTO_LOCALIZADO',
                    'TipoAmbiente':'PRODUCAO','Erros':[{'Codigo':'E2220'}]}).encode())
            assert plan['provider']=='nfe_distribution'
            raw=FIXTURE.read_bytes().replace(b'12345678000195',MATRIX.encode()).replace(b'</total>',b'</total><transp><modFrete>9</modFrete></transp>')
            if 'www1.nfe.fazenda.gov.br' in plan['url']:raw=raw.replace(b'<tpAmb>2</tpAmb>',b'<tpAmb>1</tpAmb>')
            return RemoteReply(200,response([('1','procNFe_v4.00.xsd',raw),('2','resNFe_v1.01.xsd',SUMMARY)],last='2',maximum='2',environment='1' if 'www1.nfe.fazenda.gov.br' in plan['url'] else '2'))
    app.state.reception.transport=Transport()  # No HTTP/socket implementation.
    uvicorn.run(app,host='127.0.0.1',port=int(port),log_level='warning')

def main():
    from playwright.sync_api import sync_playwright,expect
    sys.path.insert(0,str(ROOT/'tests'))
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates
    OUT.mkdir(parents=True,exist_ok=True);report={'ok':False,'checks':[],'console_errors':[]};process=None;previous_data=os.environ.get('ESCRITURA_DATA_DIR')
    try:
        with tempfile.TemporaryDirectory(prefix='reception-rebuilt-') as directory:
            root=Path(directory);os.environ['ESCRITURA_DATA_DIR']=str(root/'runner-bootstrap')
            from test_reception_remote import make_certificate,MATRIX,BRANCH,PASSWORD
            key,cert=make_certificate(MATRIX)
            pfx=root/'SYNTHETIC.P12';pfx.write_bytes(serialize_key_and_certificates(b'SYNTHETIC',key,cert,None,serialization.BestAvailableEncryption(PASSWORD)))
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            url=f'http://127.0.0.1:{port}'
            with (OUT/'server.log').open('w') as log:
                process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--server',str(root/'data'),str(port)],cwd=ROOT,env=dict(os.environ,ESCRITURA_DATA_DIR=str(root/'bootstrap'),ESCRITURA_RECEPTION_VAULT_DIR=str(root/'keys')),stdout=log,stderr=log)
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/api/health',timeout=1);break
                    except OSError:time.sleep(.2)
                else:raise RuntimeError('Synthetic server did not start')
                with sync_playwright() as p:
                    browser=p.chromium.launch(headless=True,**({'executable_path':os.environ['ESCRITURA_TEST_BROWSER']} if os.environ.get('ESCRITURA_TEST_BROWSER') else {}))
                    page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(15000)
                    page.on('pageerror',lambda e:report['console_errors'].append(str(e)))
                    requests=[]
                    page.on('request',lambda r:requests.append((r.method,r.url)))
                    def nav(label):
                        expect(page.locator('#active-company')).to_be_enabled()
                        button=page.get_by_role('navigation',name='Navegação principal').get_by_role('button',name=label,exact=True,include_hidden=True)
                        details=button.locator('xpath=ancestor::details')
                        if details.count() and details.get_attribute('open') is None:details.locator('summary').click()
                        button.click()
                    def shot(name):page.screenshot(path=str(OUT/name),full_page=True)
                    try:
                        page.goto(url);page.get_by_role('button',name='Entrar na demonstração').click()
                        expect(page.get_by_role('heading',name='Visão geral',exact=True)).to_be_visible()
                        cid=page.request.get(url+'/api/session').json()['active_company_id'];scope='/api/companies/'+str(cid)
                        before=page.request.get(url+scope+'/documents').json()
                        companies=page.request.get(url+'/api/companies').json();other=next(c for c in companies if c['id']!=cid)
                        nav('DF-e');expect(page.get_by_role('heading',name='DF-e',exact=True)).to_be_visible()
                        expect(page.get_by_text('Nenhum documento para estes filtros.',exact=True)).to_be_visible()
                        nav('NFS-e Nacional');expect(page.get_by_role('heading',name='NFS-e Nacional',exact=True)).to_be_visible()
                        box=page.locator('#adn-documents');expect(box.locator('tbody tr')).to_have_count(3)
                        expect(page.get_by_role('button',name='Consultar lote NFS-e/ADN',exact=True)).to_be_enabled()
                        expect(page.locator('select[aria-label="Ambiente de recepção"]')).to_have_count(0)
                        start=len(requests);page.reload();expect(page.locator('#active-company')).to_be_enabled();nav('DF-e');nav('NFS-e Nacional')
                        expect(box.locator('tbody tr')).to_have_count(3)
                        assert all(address.startswith(url+'/') for _,address in requests[start:]),requests[start:]
                        assert not [(method,address) for method,address in requests[start:] if method!='GET' and any(part in address for part in ['/reception/','/reception-credential'])],requests[start:]
                        report['checks'].append('Reload e navegação leem somente recursos locais; nenhum check A1, upload ou consulta externa automática; views sem seletor de ambiente')
                        page.get_by_role('tab',name='Histórico',exact=True).click()
                        history=page.locator('#adn-history')
                        expect(history.locator('tbody tr')).to_have_count(20)
                        history.get_by_role('button',name='Próxima',exact=True).click()
                        expect(history.locator('tbody tr')).to_have_count(4)
                        expect(history.get_by_role('button',name='Próxima',exact=True)).to_be_disabled()
                        history.get_by_role('button',name='Anterior',exact=True).click()
                        expect(history.locator('tbody tr')).to_have_count(20)
                        shot('receipt-history.png')
                        report['checks'].append('Histórico de 24 recibos em duas páginas, sem consulta externa')
                        page.get_by_role('tab',name='Documentos',exact=True).click()
                        box.get_by_label('Direção',exact=True).select_option('both')
                        expect(box.locator('tbody tr')).to_have_count(3)
                        box.get_by_role('button',name='Eventos',exact=True).click()
                        expect(box.get_by_role('button',name='Documento vinculado',exact=True)).to_be_visible()
                        expect(box).to_contain_text('Cancelamento')
                        shot('nfse-eventos.png')
                        box.get_by_role('button',name='XMLs e resumos',exact=True).click()
                        with page.expect_response(lambda r:'/reception/nfse_adn?' in r.url and 'competence=2026-09' in r.url and r.request.method=='GET'):
                            box.get_by_label('Competência do XML',exact=True).fill('2026-09')
                        expect(box.locator('tbody tr')).to_have_count(3)
                        assert page.locator('#workspace-panel').evaluate('(el) => el.scrollHeight <= el.clientHeight + 1')
                        with page.expect_download() as download:box.get_by_role('link',name='Exportar acervo CSV').click()
                        csv=Path(download.value.path()).read_text(encoding='utf-8-sig');assert '2026-09-01' in csv and ';both;' in csv and '2026-11' in csv
                        same_party=box.get_by_role('row').filter(has_text='NFS-e 3')
                        with page.expect_download() as download:same_party.get_by_role('link',name='XML',exact=True).click()
                        assert b'<NFSe' in Path(download.value.path()).read_bytes()
                        same_party.get_by_role('button',name='DANFSe',exact=True).click()
                        pdf=page.get_by_role('dialog',name='DANFSe · NFS-e 3')
                        expect(pdf.get_by_label('Zoom',exact=True)).to_be_enabled()
                        expect(pdf.locator('canvas')).to_have_count(1)
                        pdf.get_by_role('button',name='Ampliar',exact=True).click()
                        expect(pdf.get_by_role('button',name='Restaurar',exact=True)).to_be_visible()
                        pdf.get_by_label('Zoom',exact=True).select_option('fit')
                        page.keyboard.press('Escape');expect(pdf).not_to_be_visible()
                        shot('nfse-local-acervo.png')
                        box.get_by_role('button',name='Versões (2)',exact=True).click()
                        versions=page.get_by_role('dialog',name='Versões e origens · NFS-e 3')
                        expect(versions.locator('tbody tr')).to_have_count(2);expect(versions).to_contain_text('3 recepção(ões)')
                        expect(versions).to_contain_text('Os originais têm hashes distintos')
                        with page.expect_download() as download:versions.get_by_role('link',name='XML',exact=True).first.click()
                        assert b'PRESTADOR SINTETICO' in Path(download.value.path()).read_bytes()
                        shot('nfse-versions.png');page.keyboard.press('Escape')
                        page.get_by_role('tab',name='Histórico',exact=True).click()
                        with page.expect_download() as download:history.get_by_role('link',name='Exportar recepções CSV',exact=True).click()
                        import csv as csv_module,io
                        sources=list(csv_module.DictReader(io.StringIO(Path(download.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'))
                        assert len(sources)==5 and len({r['nsu'] for r in sources})==5
                        nav('DF-e');nav('NFS-e Nacional')
                        page.get_by_role('tab',name='Documentos',exact=True).click()
                        expect(box.locator('tbody tr')).to_have_count(3);expect(versions).not_to_be_visible()
                        report['checks'].append('ADN com subguias compactas, filtros, XML, DANFSe, versões e CSV de origens')

                        page.get_by_role('tab',name='Consulta e certificado',exact=True).click()
                        expect(page.get_by_text('Certificado A1 da empresa',exact=True)).to_be_visible()
                        page.get_by_role('button',name='Configurar empresa',exact=True).click()
                        dialog=page.get_by_role('dialog',name='Editar empresa')
                        expect(dialog.get_by_role('tab',name='Recepção fiscal',exact=True)).to_have_attribute('aria-selected','true')
                        dialog.get_by_label('Ambiente padrão DF-e',exact=True).select_option('production');dialog.get_by_label('Ambiente padrão NFS-e',exact=True).select_option('production')
                        for checkbox in dialog.get_by_role('checkbox',name='Produção',exact=True).all():checkbox.check()
                        dialog.get_by_role('checkbox',name='Homologação',exact=True).check();dialog.get_by_role('checkbox',name='Produção restrita',exact=True).check()
                        dialog.get_by_label('Arquivo A1',exact=True).set_input_files(str(pfx));dialog.get_by_label('Senha de proteção do A1',exact=True).fill('WRONG-SYNTHETIC')
                        dialog.get_by_role('button',name='Salvar recepção fiscal').click();expect(dialog.get_by_role('alert')).to_contain_text('Não foi possível carregar o A1')
                        expect(dialog.get_by_label('Senha de proteção do A1',exact=True)).to_have_value('')
                        dialog.get_by_label('Arquivo A1',exact=True).set_input_files(str(pfx));dialog.get_by_label('Senha de proteção do A1',exact=True).fill(PASSWORD.decode())
                        with page.expect_response(lambda r:r.url.endswith(scope+'/reception-settings') and r.request.method=='PUT') as saved:
                            dialog.get_by_role('button',name='Salvar recepção fiscal').click()
                        assert saved.value.ok;expect(dialog.get_by_text('A1 protegido no cofre.',exact=False)).to_be_visible()
                        assert PASSWORD.decode() not in page.request.get(url+scope+'/reception-settings').text()
                        manual=dialog.get_by_role('region',name='Ajuste manual de NSU')
                        expect(manual.get_by_label('NSU NFS-e Nacional Produção restrita',exact=True)).to_have_value('000000000000006')
                        manual.get_by_label('NSU DF-e Homologação',exact=True).fill('12')
                        expect(manual.get_by_role('button',name='Aplicar NSU DF-e Homologação',exact=True)).to_be_disabled()
                        manual.get_by_label('Motivo do ajuste de NSU',exact=True).fill('Reconferência da faixa sintética')
                        manual.get_by_role('checkbox',name='Confirmo o ajuste deste serviço e ambiente, sem apagar documentos.',exact=True).check()
                        with page.expect_response(lambda r:r.url.endswith('/reception-settings/cursor') and r.request.method=='PUT') as adjusted:
                            manual.get_by_role('button',name='Aplicar NSU DF-e Homologação',exact=True).click()
                        assert adjusted.value.ok
                        expect(manual.get_by_label('NSU DF-e Homologação',exact=True)).to_have_value('000000000000012')
                        expect(manual.get_by_label('NSU DF-e Produção',exact=True)).to_have_value('000000000000000')
                        shot('company-manual-nsu.png')
                        report['checks'].append('Campos NSU por fonte/ambiente refletem estado automático e ajuste manual confirmado sem cruzamento')
                        shot('company-a1.png');dialog.get_by_role('button',name='Cancelar',exact=True).click()
                        nav('DF-e');expect(page.locator('.dfe-status')).to_contain_text('Produção')
                        page.get_by_role('tab',name='Consulta e certificado',exact=True).click()
                        page.get_by_role('button',name='Conferir A1 local').click();expect(page.get_by_text('A1, identidade e validade conferidos localmente.',exact=False)).to_be_visible()
                        page.get_by_role('tab',name='Documentos',exact=True).click()
                        dfe=page.locator('#dfe-documents')
                        page.get_by_role('button',name='Consultar lote DF-e',exact=True).click()
                        expect(dfe.locator('tbody tr')).to_have_count(2)
                        summary=dfe.get_by_role('row').filter(has_text='Resumo NF-e')
                        expect(summary).to_contain_text('Resumo')
                        with page.expect_download() as download:summary.get_by_role('link',name='XML',exact=True).click()
                        assert b'resNFe' in Path(download.value.path()).read_bytes()
                        assert before==page.request.get(url+scope+'/documents').json()
                        shot('dfe-local-documents.png')
                        full=dfe.get_by_role('row').filter(has_text='NF-e 42')
                        expect(full.get_by_role('button',name='Conferir',exact=True)).to_be_visible()
                        full.get_by_role('button',name='DANFE',exact=True).click()
                        pdf=page.get_by_role('dialog',name='DANFE · NF-e 42')
                        expect(pdf.get_by_label('Zoom',exact=True)).to_be_enabled()
                        expect(pdf.locator('canvas')).to_have_count(1)
                        pdf.get_by_role('button',name='Ampliar',exact=True).click()
                        expect(pdf.get_by_role('button',name='Restaurar',exact=True)).to_be_visible()
                        pdf.get_by_label('Zoom',exact=True).select_option('fit')
                        page.keyboard.press('Escape');expect(pdf).not_to_be_visible()
                        full.get_by_role('button',name='Versões',exact=True).click()
                        expect(page.get_by_role('dialog',name='Versões e origens · NF-e 42')).to_contain_text('Hash SHA-256');page.keyboard.press('Escape')
                        full.get_by_role('button',name='Recibo',exact=True).click()
                        expect(page.get_by_role('dialog',name='Log da recepção')).to_contain_text('NSU confirmado');page.keyboard.press('Escape')
                        assert page.locator('#workspace-panel').evaluate('(el) => el.scrollHeight <= el.clientHeight + 1')
                        page.get_by_role('tab',name='Histórico',exact=True).click()
                        expect(page.locator('#dfe-history')).to_contain_text('Recebido para conferência')
                        page.get_by_role('tab',name='Escrituração',exact=True).click()
                        expect(page.get_by_role('heading',name='Escrituração automática')).to_be_visible()
                        page.get_by_role('button',name='Regras fiscais (0)').click()
                        expect(page.get_by_role('dialog',name='Regras fiscais da escrituração DF-e')).to_be_visible()
                        page.keyboard.press('Escape')
                        report['checks'].append('DF-e com grid em uma página, subguias e modais acessíveis de DANFE, versões, recibos e regras')
                        report['checks'].append('Cadastro A1 sintético com senha inválida/válida, cofre sem leitura de segredo, consulta NFe por stub e download sem escrituração')
                        nav('NFS-e Nacional');expect(page.locator('.dfe-status')).to_contain_text('Produção')
                        page.get_by_role('tab',name='Documentos',exact=True).click()
                        box.get_by_label('Direção',exact=True).select_option('')
                        box.get_by_label('Competência do XML',exact=True).fill('')
                        page.get_by_role('button',name='Consultar lote NFS-e/ADN',exact=True).click()
                        expect(page.get_by_text('3 lote(s) · 2 recebido(s)',exact=False)).to_be_visible()
                        expect(page.get_by_role('button',name='Nenhum novo documento',exact=True)).to_be_visible()
                        expect(page.locator('.dfe-status')).to_contain_text('000000000000002')
                        shot('nfse-stream-completed.png')
                        report['checks'].append('ADN produção por stub: dois lotes, NSU automático, fim E2220')
                        page.get_by_role('tab',name='Escrituração',exact=True).click()
                        page.get_by_role('button',name='Configurar automação').click()
                        automation=page.get_by_role('dialog',name='Automação da escrituração de serviços')
                        expect(automation.get_by_label('Escriturar serviços prestados')).to_be_visible()
                        expect(automation.get_by_label('Escriturar serviços tomados')).to_be_visible()
                        page.keyboard.press('Escape')
                        page.get_by_role('button',name='Abrir apuração assistida').click()
                        expect(page.get_by_role('heading',name='Base escriturada de serviços')).to_be_visible()
                        nav('Escrituração e documentos')
                        for operation in ('Entradas','Saídas','Serviços tomados','Serviços prestados'):
                            expect(page.get_by_role('tab',name=operation,exact=True)).to_be_visible()
                        page.get_by_role('tab',name='Serviços tomados',exact=True).click()
                        page.get_by_role('button',name='Novo documento',exact=True).click()
                        form=page.get_by_role('dialog',name='Nova NFS-e manual')
                        expect(form.get_by_label('Operação')).to_have_value('incoming')
                        form.get_by_label('Número da nota').fill('81092')
                        form.get_by_label('Prestador',exact=True).fill('Prestador sintético')
                        form.get_by_label('CPF/CNPJ',exact=True).fill(BRANCH)
                        form.get_by_label('Município de incidência (IBGE)',exact=True).fill('3550308')
                        form.get_by_label('Código do serviço').fill('010101')
                        form.get_by_label('Valor do serviço').fill('123,45')
                        form.get_by_label('Descrição do serviço').fill('Lançamento manual de teste')
                        form.get_by_role('tab',name='ISS e retenções').click()
                        form.get_by_label('Base do ISS',exact=True).fill('100,00')
                        form.get_by_label('ISS',exact=True).fill('5,00')
                        shot('nfse-manual.png')
                        form.get_by_role('button',name='Salvar nota',exact=True).click()
                        expect(form).not_to_be_visible()
                        note=page.get_by_role('row').filter(has_text='81092')
                        expect(note).to_contain_text('Manual')
                        note.get_by_role('button',name='Escriturar',exact=True).click()
                        booking=page.get_by_role('dialog',name='Confirmar escrituração de serviços')
                        expect(booking).to_be_visible()
                        booking.get_by_label('Observação da escrituração').fill('Escrituração sintética')
                        booking.get_by_role('button',name='Confirmar escrituração').click()
                        expect(note).to_contain_text('Escriturada')
                        page.get_by_role('tab',name='Serviços prestados',exact=True).click()
                        expect(note).not_to_be_visible()
                        report['checks'].append('Entradas, saídas e serviços na mesma tela. NFS-e tomada lançada em modal e escriturada sem XML.')
                        nav('Certificados digitais')
                        expect(page.get_by_role('heading',name='Certificados digitais')).to_be_visible()
                        expect(page.get_by_role('row').filter(has_text='A vencer')).to_have_count(1)
                        page.get_by_role('button',name='Substituir',exact=True).click()
                        expect(page.get_by_role('dialog',name='Substituir certificado A1')).to_be_visible()
                        shot('certificates-manager.png');page.keyboard.press('Escape')
                        report['checks'].append('Automação por livro, apuração de serviços e inventário A1 com alerta e troca')
                        nav('Empresas');page.get_by_role('button',name='Ativar empresa '+other['name'],exact=True).click();nav('NFS-e Nacional')
                        expect(box.get_by_text('Nenhum documento para estes filtros.',exact=True)).to_be_visible()
                        page.set_viewport_size({'width':390,'height':844});page.locator('#workspace-panel').evaluate('(e)=>e.scrollTop=0');shot('nfse-mobile.png')
                        report['checks'].append('Troca de empresa limpa o acervo e mantém isolamento; layout móvel')
                        assert not report['console_errors'],report['console_errors'];report['ok']=True
                    except Exception:
                        shot('failure.png');(OUT/'failure-visible.txt').write_text(page.locator('body').inner_text());raise
                    finally:browser.close()
    except Exception as e:report.update(error=str(e),traceback=traceback.format_exc())
    finally:
        if process:process.terminate();process.wait(timeout=15)
        if previous_data is None:os.environ.pop('ESCRITURA_DATA_DIR',None)
        else:os.environ['ESCRITURA_DATA_DIR']=previous_data
        (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['ok'] else 1

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--server':server(sys.argv[2],sys.argv[3])
    else:raise SystemExit(main())
