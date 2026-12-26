import csv
import io
from fastapi import Body, Request
from fastapi.responses import Response
from .core import DomainError
from .permissions import require
from . import service_accounting, service_profiles, service_register, service_reports, service_workflow


def register(app,core,actor,check_period):
    base='/api/companies/{cid}/service-books'
    def uid(req): return req.state.session['user']['id']

    @app.get(base)
    def inventory(cid:int,request:Request,period:str):
        check_period(request,period)
        return service_workflow.review(core,cid,uid(request),dict(request.query_params))

    @app.post(base+'/manual',status_code=201)
    def manual(cid:int,request:Request,payload:dict=Body(...)):
        from .manual_service import save
        from .core import iso_date
        check_period(request,iso_date(payload.get('posting_date'),'Escrituração')[:7])
        return save(core,cid,uid(request),actor(request),payload)

    @app.put(base+'/manual/{did}')
    def edit_manual(cid:int,did:int,request:Request,payload:dict=Body(...)):
        from .manual_service import save
        from .core import iso_date
        check_period(request,iso_date(payload.get('posting_date'),'Escrituração')[:7])
        return save(core,cid,uid(request),actor(request),payload,did,lambda old_period:check_period(request,old_period))

    @app.post(base+'/confirm')
    def book(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return service_workflow.apply_books(core,cid,uid(request),actor(request),payload)

    @app.get(base+'/record/{did}')
    def registered(cid:int,did:int,request:Request):
        with core.db.read(snapshot=True) as conn:
            require(conn,uid(request),cid,'fiscal.documents','read')
            row=next((r for r in service_register.collect(core,conn,cid) if r['document_id']==did),None)
            if row is None: raise DomainError('Registro de serviços não encontrado.',404,'not_found')
            check_period(request,row['period'])
            return row

    @app.get(base+'/profiles')
    def profiles(cid:int,request:Request):
        with core.db.read() as conn:
            require(conn,uid(request),cid,'fiscal.documents','read')
            return service_profiles.profiles(conn,cid)

    @app.post(base+'/profiles')
    def publish(cid:int,request:Request,payload:dict=Body(...)):
        return service_profiles.publish(core,cid,uid(request),actor(request),payload)

    @app.post(base+'/classify')
    def classify(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return service_register.classify_establishment(core,cid,uid(request),actor(request),payload)

    @app.post(base+'/versions')
    def select(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return service_register.choose_version(core,cid,uid(request),actor(request),payload)

    @app.post(base+'/adjust')
    def adjust(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,payload.get('period'))
        return service_workflow.adjustment(core,cid,uid(request),actor(request),payload)

    @app.post(base+'/accounting/{action}')
    def accounting(cid:int,action:str,request:Request,payload:dict=Body(...)):
        if action not in ('preview','confirm'): raise DomainError('Ação inválida.')
        check_period(request,payload.get('period'))
        return service_accounting.integrate(core,cid,uid(request),actor(request),payload,action=='confirm')

    @app.post(base+'/event-without-movement')
    def event_without_movement(cid:int,request:Request,payload:dict=Body(...)):
        from .service_event_review import register as register_event
        check_period(request,payload.get('period'))
        return register_event(core,cid,uid(request),actor(request),payload)

    @app.post(base+'/correct')
    def correct(cid:int,request:Request,payload:dict=Body(...)):
        check_period(request,str(payload.get('date',''))[:7])
        return service_accounting.correct(core,cid,uid(request),actor(request),payload)

    @app.get(base+'/journals/{jid}')
    def journal(cid:int,jid:int,request:Request):
        with core.db.read(snapshot=True) as conn:
            require(conn,uid(request),cid,'accounting.journals','read')
            result=core._journal(conn,cid,jid)
            check_period(request,result['period'])
            return result

    @app.get(base+'/sources/{sid}/{kind}')
    def original(cid:int,sid:str,kind:str,request:Request):
        with core.db.read() as conn:
            require(conn,uid(request),cid,'fiscal.documents','export')
            s=service_register.records(conn,cid,service_register.SOURCE).get(sid)
            if not s: raise DomainError('Origem indisponível para esta empresa.',404,'not_found')
            raw=service_register.read_original(conn,cid,s)
        if kind=='xml': return Response(raw,media_type='application/xml',headers={'Content-Disposition':'attachment; filename="origem.xml"'})
        if kind!='pdf' or s['kind']!='note': raise DomainError('DANFSe indisponível para este tipo de documento. O XML está disponível.',422)
        from .auxiliary import render_danfe
        pdf,renderer=render_danfe(raw,document_preview=True)
        return Response(pdf,media_type='application/pdf',headers={'X-Document-Renderer':renderer,'Cache-Control':'no-store'})

    @app.get(base+'/reports/{kind}')
    def report(cid:int,kind:str,request:Request,period:str,format:str='json'):
        check_period(request,period)
        data=service_reports.report(core,cid,uid(request),kind,dict(request.query_params))
        if format=='json': return data
        with core.db.read() as conn: require(conn,uid(request),cid,'fiscal.reports','export')
        if format=='pdf':
            from .service_print import render
            raw,mime=render(data,kind)
        elif format=='csv':
            from .service_print import LABELS
            from .report_exports import display
            stream=io.StringIO(newline='')
            rows=data['rows']; keys=list(dict.fromkeys(k for r in rows for k in r)) or ['document','total_cents']
            keys=[k for k in keys if k!='ref']
            writer=csv.writer(stream,delimiter=';');writer.writerow([LABELS.get(k,k) for k in keys])
            for r in rows:
                fields=[]
                for k in keys:
                    value=r.get(k)
                    # Centavos são formatados como número, inclusive no estorno.
                    # A proteção de planilha vale para os campos de texto.
                    if k.endswith('_cents'):
                        value=display(k,value)
                    elif isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')):
                        value="'"+value
                    fields.append(value)
                writer.writerow(fields)
            raw=stream.getvalue().encode('utf-8-sig');mime='text/csv'
        else:
            from .report_exports import export_report
            raw,mime=export_report(data,format)
        return Response(raw,media_type=mime,headers={'Content-Disposition':f'attachment; filename="servicos-{kind}-{period}.{format}"','Cache-Control':'no-store'})
