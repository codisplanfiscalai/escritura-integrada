"""Recepção fiscal, acesso aos originais e preparação da escrituração."""
import json
from fastapi import Body, Request
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException
from .core import DomainError
from .reception_workspace import ReceptionWorkspace
from .reception_vault import CompanyA1Vault
from fastapi.responses import Response
from .reception_service import ReceptionService


def register(app,core,actor,check_period):
    from .certificate_manager import register as register_certificates
    register_certificates(app,core,actor)
    app.state.reception = ReceptionService(core)
    from .reception_automation import ReceptionAutomation
    app.state.reception_automation = ReceptionAutomation(core, app.state.reception)

    from .nfe_manifestation import Manifestation

    def manifestation():
        return Manifestation(core,app.state.reception)

    @app.get('/api/companies/{cid}/reception/nfe_distribution/manifestation/{receipt}/{nsu}')
    def manifestation_status(cid:int,receipt:str,nsu:str,request:Request):
        return manifestation().status(cid,request.state.session['user']['id'],receipt,nsu)

    @app.post('/api/companies/{cid}/reception/nfe_distribution/manifestation/{receipt}/{nsu}')
    def manifestation_send(cid:int,receipt:str,nsu:str,request:Request,payload:dict=Body(...)):
        return manifestation().send(cid,request.state.session['user']['id'],actor(request),receipt,nsu,payload)

    def workspace():
        return ReceptionWorkspace(core,app.state.reception)

    @app.get('/api/companies/{cid}/service-bookkeeping-profile')
    def service_profile(cid:int,request:Request):
        from .service_bookkeeping import settings
        from .permissions import require
        with core.db.read() as conn:
            require(conn,request.state.session['user']['id'],cid,'fiscal.imports','read')
            return settings(conn,cid)

    @app.put('/api/companies/{cid}/service-bookkeeping-profile')
    def save_service_profile(cid:int,request:Request,payload:dict=Body(...)):
        from .service_bookkeeping import save
        return save(core.db,cid,request.state.session['user']['id'],actor(request),payload)

    @app.get('/api/companies/{cid}/service-bookkeeping-profile/report')
    def service_report(cid:int,request:Request,period:str):
        import csv,io
        from .service_bookkeeping import report
        from .permissions import require
        check_period(request,period)
        with core.db.read() as conn: require(conn,request.state.session['user']['id'],cid,'fiscal.reports','export')
        result=report(core,cid,period);out=io.StringIO(newline='');writer=csv.writer(out,delimiter=';')
        columns=['id','number','direction','partner','issue_date','posting_date','declared_competence','accounting','base','iss','iss_withheld','profile_version']
        writer.writerow(columns)
        for row in result['rows']:
            values=[str(row.get(k) if row.get(k) is not None else '') for k in columns]
            writer.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in values])
        return Response(out.getvalue().encode('utf-8-sig'),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="servicos-'+period+'.csv"','Cache-Control':'no-store'})

    @app.put('/api/companies/{cid}/reception/nfe_distribution/bookkeeping-settings')
    def dfe_bookkeeping_settings(cid:int,request:Request,payload:dict=Body(...)):
        from .reception_posting import save
        return save(core.db,cid,request.state.session['user']['id'],actor(request),payload)

    @app.put('/api/companies/{cid}/reception/nfse_adn/bookkeeping-settings')
    def adn_bookkeeping_settings(cid:int,request:Request,payload:dict=Body(...)):
        from .adn_posting import save
        return save(core,cid,request.state.session['user']['id'],actor(request),payload)

    @app.post('/api/companies/{cid}/reception/{provider}/bookkeeping-preview')
    def bookkeeping_preview(cid:int,provider:str,request:Request,payload:dict=Body(...)):
        from .reception_bookkeeping import prepare
        check_period(request,payload.get('period'))
        return prepare(core,app.state.reception,cid,request.state.session['user']['id'],actor(request),provider,payload)

    @app.get('/api/companies/{cid}/imports/reception/receipts/{key}/documents/{nsu}/auxiliary')
    def reception_auxiliary(cid:int,key:str,nsu:str,request:Request):
        from .auxiliary import render_danfe
        metadata,raw=app.state.reception.document(cid,key,nsu,request.state.session['user']['id'])
        pdf,renderer=render_danfe(raw,document_preview=True)
        return Response(pdf,media_type='application/pdf',headers={'Content-Disposition':'inline; filename="documento-auxiliar.pdf"',
            'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Document-Renderer':renderer})

    @app.get('/api/companies/{cid}/reception/{provider}')
    def overview(cid:int,provider:str,request:Request,year:int,environment:str|None=None,query:str='',offset:int=0,direction:str='',competence:str='',target:str='',category:str=''):
        return workspace().overview(cid,request.state.session['user']['id'],provider,environment,year,query,offset,direction,competence,target,category)

    @app.get('/api/companies/{cid}/reception/{provider}/receipts')
    def receipt_history(cid:int,provider:str,request:Request,environment:str,year:int,offset:int=0,target:str=''):
        return workspace().receipt_history(cid,request.state.session['user']['id'],provider,environment,year,offset,target)

    @app.get('/api/companies/{cid}/reception/{provider}/report')
    def report(cid:int,provider:str,request:Request,environment:str,year:int,query:str='',direction:str='',competence:str='',view:str='documents',target:str='',category:str=''):
        raw=workspace().report(cid,request.state.session['user']['id'],provider,environment,year,query,direction,competence,view,target,category)
        return Response(raw,media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="acervo-'+provider+'-'+str(year)+'.csv"'})

    @app.get('/api/companies/{cid}/reception/{provider}/documents/{rid}')
    def versions(cid:int,provider:str,rid:str,request:Request,environment:str,year:int,offset:int=0,target:str=''):
        return workspace().versions(cid,request.state.session['user']['id'],provider,environment,year,rid,offset,target)

    @app.post('/api/companies/{cid}/reception/{provider}/check')
    def check(cid:int,provider:str,request:Request,payload:dict=Body(...)):
        return workspace().check(cid,request.state.session['user']['id'],provider,payload)

    @app.post('/api/companies/{cid}/reception/{provider}/query')
    def capture(cid:int,provider:str,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return workspace().capture(cid,request.state.session['user']['id'],actor(request),provider,payload)

    @app.get('/api/companies/{cid}/reception-automation')
    def automation_settings(cid:int,request:Request):
        return app.state.reception_automation.settings(cid,request.state.session['user']['id'])

    @app.put('/api/companies/{cid}/reception-automation/{provider}')
    def automation_save(cid:int,provider:str,request:Request,payload:dict=Body(...)):
        return app.state.reception_automation.save(cid,request.state.session['user']['id'],actor(request),provider,payload)

    @app.get('/api/companies/{cid}/reception-settings')
    def settings(cid:int,request:Request,target:str=''):
        return workspace().settings(cid,request.state.session['user']['id'],target)

    @app.put('/api/companies/{cid}/reception-settings')
    def save_settings(cid:int,request:Request,payload:dict=Body(...)):
        return workspace().save_settings(cid,request.state.session['user']['id'],actor(request),payload)

    @app.put('/api/companies/{cid}/reception-settings/cursor')
    def adjust_cursor(cid:int,request:Request,payload:dict=Body(...)):
        return workspace().adjust_cursor(cid,request.state.session['user']['id'],actor(request),payload)

    @app.put('/api/companies/{cid}/reception-credential')
    def update_credential(cid:int,request:Request,payload:dict=Body(...)):
        return CompanyA1Vault(core.db).update(cid,request.state.session['user']['id'],actor(request),payload)

    @app.post('/api/companies/{cid}/reception-credential')
    async def upload(cid:int,request:Request):
        received=0
        async def limited_receive():
            nonlocal received
            message=await request.receive();received+=len(message.get('body',b''))
            if received>6000000:raise MultiPartException('Upload A1 excede o limite de 5 MB.')
            return message
        bounded=Request(request.scope,receive=limited_receive)
        try:
            async with bounded.form(max_files=1,max_fields=2,max_part_size=6000000) as form:
                if set(form)!={'certificate','password','options'} or len(form.multi_items())!=3:raise ValueError()
                file=form['certificate']
                if not hasattr(file,'read') or not isinstance(form['password'],str) or not isinstance(form['options'],str) or len(form['options'])>4096:raise ValueError()
                raw=await file.read(5000001);options=json.loads(form['options'])
                return await run_in_threadpool(CompanyA1Vault(core.db).save,cid,request.state.session['user']['id'],actor(request),raw,form['password'],options)
        except (ValueError,TypeError,KeyError):raise DomainError('Confira o arquivo A1 e os parâmetros.') from None

    @app.post('/api/companies/{cid}/imports/reception/query')
    def query(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return app.state.reception.query(cid,payload,actor(request),request.state.session['user']['id'])

    @app.get('/api/companies/{cid}/imports/reception/receipts/{key}')
    def receipt(cid:int,key:str,request:Request):
        return app.state.reception.receipt(cid,key,request.state.session['user']['id'])

    @app.get('/api/companies/{cid}/imports/reception/receipts/{key}/download')
    def download(cid:int,key:str,request:Request):
        metadata,raw=app.state.reception.receipt(cid,key,request.state.session['user']['id'],export=True)
        extension='.xml' if metadata['provider']=='nfe_distribution' else '.json'
        return Response(raw,media_type='application/octet-stream',headers={
            'Content-Disposition':f'attachment; filename="recepcao-{key}{extension}"'})

    @app.get('/api/companies/{cid}/imports/reception/receipts/{key}/documents/{nsu}/download')
    def document(cid:int,key:str,nsu:str,request:Request):
        metadata,raw=app.state.reception.document(cid,key,nsu,request.state.session['user']['id'])
        return Response(raw,media_type='application/octet-stream',headers={
            'Content-Disposition':f'attachment; filename="documento-{key}-{metadata["nsu"]}.xml"'})

    @app.post('/api/companies/{cid}/imports/reception/receipts/{key}/preview')
    def preview(cid:int,key:str,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return app.state.reception.preview(cid,key,payload,actor(request),request.state.session['user']['id'])
