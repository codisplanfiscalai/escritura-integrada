"""HTTP API e frontend no mesmo processo — Windows, Linux e contêiner."""
from __future__ import annotations

import hmac
import os
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Request
from starlette.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response

from . import __version__
from .business import BusinessCore as Core
from .core import DomainError, digest, iso_date, period, select_one
from .db import ContextConflict, configured_database, request_context
from .web_mfa import ACCOUNT_ROUTES, LOGIN as MFA_LOGIN, PATH as MFA_ACCOUNT, WebMFA

COOKIE = "escritura_session"


def create_app(data_dir=None, demo=False):
    demo = bool(demo or os.environ.get("ESCRITURA_DEMO") == "1")
    database = configured_database(data_dir)
    core = Core(database, demo)
    web_mfa = WebMFA(core)
    from .auditor import AuditorWorker
    from contextlib import asynccontextmanager
    import asyncio
    from . import installers
    worker=AuditorWorker(core)
    @asynccontextmanager
    async def lifespan(application):
        worker.recover()
        installer_task = asyncio.create_task(installers.publish_to_minio(application.state.distribution)) if not demo else None
        if not demo:
            application.state.backups.start()
        from .import_package_cleanup import scheduler
        cleanup_task = asyncio.create_task(scheduler(database))
        integration_task = asyncio.create_task(application.state.integrations.run())
        nfstock_task = None if demo else asyncio.create_task(application.state.nfstock.run())
        reception_task = None if demo else asyncio.create_task(application.state.reception_automation.run())
        from .assisted_sync import run as run_assisted
        from .intake import run as run_intake
        from .nfce_download_monitor import run as run_nfce_downloads
        nfce_download_task = asyncio.create_task(run_nfce_downloads(database))
        inbox_task = asyncio.create_task(run_intake(database))
        assisted_task = None if demo else asyncio.create_task(run_assisted(database))
        from .product_analysis_exports import run as run_product_exports
        export_task = asyncio.create_task(run_product_exports(core))
        operator_task = asyncio.create_task(application.state.assistant_operator_worker())
        try: yield
        finally:
            export_task.cancel()
            operator_task.cancel()
            if installer_task:
                installer_task.cancel()
            nfce_download_task.cancel()
            inbox_task.cancel()
            if reception_task: reception_task.cancel()
            if assisted_task: assisted_task.cancel()
            cleanup_task.cancel()
            integration_task.cancel()
            if nfstock_task: nfstock_task.cancel()
            import contextlib
            with contextlib.suppress(asyncio.CancelledError): await nfce_download_task
            with contextlib.suppress(asyncio.CancelledError): await inbox_task
            with contextlib.suppress(asyncio.CancelledError): await export_task
            if assisted_task:
                with contextlib.suppress(asyncio.CancelledError): await assisted_task
            if reception_task:
                with contextlib.suppress(asyncio.CancelledError): await reception_task
            with contextlib.suppress(asyncio.CancelledError): await cleanup_task
            with contextlib.suppress(asyncio.CancelledError): await integration_task
            if nfstock_task:
                with contextlib.suppress(asyncio.CancelledError): await nfstock_task
            await asyncio.to_thread(worker.close)
            await asyncio.to_thread(application.state.backups.close)
    application = FastAPI(lifespan=lifespan, title="Escritura Integrada", version=__version__, docs_url=None, redoc_url=None)
    application.state.core = core
    application.state.db = database
    application.state.auditor = worker
    application.state.demo = demo
    installers.register(application)
    from . import monitor_distribution
    monitor_distribution.register(application)
    from .import_package_cleanup import register as register_package_cleanup
    register_package_cleanup(application, core, actor=lambda request: request.state.session['user']['username'])
    from .operational_settings import register as register_operational_settings
    register_operational_settings(application, core, actor=lambda request: request.state.session['user']['username'])
    from .fiscal_library_api import register_fiscal_library_routes
    register_fiscal_library_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .product_analysis_api import register as register_product_analysis
    register_product_analysis(application, core, lambda request: request.state.session['user']['username'])
    from .fiscal_api import register_fiscal_routes
    register_fiscal_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .document_preview import register as register_document_preview
    register_document_preview(application, core)
    from .plan_manager import register as register_plan_manager
    register_plan_manager(application, core, actor=lambda request: request.state.session["user"]["username"])
    from .fiscal_sales_accounting import register as register_sales_accounting
    register_sales_accounting(application, core, actor=lambda request: request.state.session["user"]["username"])
    from .accounting_settings import register as register_accounting_settings
    register_accounting_settings(application, core, actor=lambda request: request.state.session["user"]["username"])
    from .account_plan_api import register_account_plan_routes
    register_account_plan_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .fiscal_series_operations import register as register_fiscal_series
    register_fiscal_series(application,core,actor=lambda request:request.state.session["user"]["username"])
    from .bulk_api import register_bulk_routes
    register_bulk_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .shared_registration_api import register_routes as register_shared_routes
    register_shared_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .accounting_responsibility import register as register_accounting_responsibility
    register_accounting_responsibility(application, database)
    from .third_party_api import register_third_party_routes
    register_third_party_routes(application, core, actor=lambda request: request.state.session['user']['username'])
    from .lookups import LookupService
    application.state.lookups = LookupService(database)
    from .docker_updates import register as register_docker_updates
    register_docker_updates(application, core)
    from .backups import register as register_backups
    register_backups(application, core)
    from .postgres_manager import register as register_postgres_manager
    register_postgres_manager(application, database)
    from .minio_manager import register as register_minio_manager
    register_minio_manager(application, database)
    from .minio_admin import register as register_minio_admin
    from .sqlite_manager import register as register_sqlite_manager
    from .local_storage_manager import register as register_local_storage
    register_minio_admin(application, database)
    register_sqlite_manager(application, database)
    register_local_storage(application, database)
    from . import vendor_consoles
    vendor_consoles.register(application, core, database, demo)
    from .integrations import register as register_integrations
    register_integrations(application, database)
    from .nfstock import register as register_nfstock
    register_nfstock(application, database)
    frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    from .installation_identity import register as register_installation_identity, branded_html
    register_installation_identity(application, database, frontend, demo)

    @application.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)

    @application.exception_handler(ContextConflict)
    async def context_error(request, exc):
        return JSONResponse({"detail": str(exc), "code": "stale_context"}, status_code=409)

    @application.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request, exc):
        return JSONResponse({"detail": "Código, CNPJ, identificação ou vínculo já utilizado, ou referência incompatível. Confira os dados antes de salvar.", "code": "constraint_conflict"}, status_code=409)

    @application.exception_handler(sqlite3.OperationalError)
    async def database_error(request, exc):
        # No paths, SQL, or stored personal data in public error responses.
        return JSONResponse({"detail": "O banco não concluiu a operação. Tente novamente; se persistir, confira disponibilidade e permissões do diretório de dados.", "code": "database_unavailable"}, status_code=503)

    if database.backend == 'postgresql':
        import psycopg
        from .postgres_backend import PostgresUnavailable
        application.add_exception_handler(psycopg.IntegrityError,integrity_error)
        application.add_exception_handler(psycopg.OperationalError,database_error)
        application.add_exception_handler(PostgresUnavailable,database_error)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        fields = ", ".join(".".join(str(x) for x in e["loc"][1:]) or "corpo" for e in exc.errors())
        return JSONResponse({"detail": "Dados inválidos ou incompletos: " + fields + ".", "code": "invalid_request"}, status_code=422)

    @application.middleware("http")
    async def session_and_security(request: Request, call_next):
        path, method = request.url.path, request.method
        mutating = method in {"POST", "PUT", "PATCH", "DELETE"}
        public = {"/api/health", "/api/session", "/api/setup", "/api/login", "/api/demo-login", "/api/installation-identity", MFA_LOGIN}
        ctx_token = None
        if path.startswith(vendor_consoles.ROOT):
            session = await run_in_threadpool(vendor_consoles.app_session, core, request)
            if not session['authenticated']:
                return vendor_consoles.page_error(401, 'Entre no Escritura para abrir a ferramenta.')
            if session['user']['role'] != 'admin' or demo:
                return vendor_consoles.page_error(403, 'Esta ferramenta é reservada à administração.')
            if method not in vendor_consoles.SAFE and not vendor_consoles.same_origin(request):
                return vendor_consoles.page_error(403, 'Origem da requisição não autorizada.')
            request.state.console_session = session
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "same-origin"
            policy = "frame-ancestors 'none'; object-src 'none';"
            if path.startswith('/ferramentas/sqlite/'):
                policy += (" default-src 'self'; script-src 'self' 'unsafe-inline';"
                           " style-src 'self' 'unsafe-inline'; img-src 'self' data:; form-action 'self';")
            response.headers.append("Content-Security-Policy", policy)
            return response
        # The public readiness probe must reach its own database check even
        # when session tables cannot be read or a browser sends a stale cookie.
        if path.startswith("/api/") and not (path == "/api/health" and method == "GET"):
            if mutating:
                content_length = request.headers.get("content-length")
                if path.startswith("/api/system/installation-identity/assets/") and method == "POST" and not content_length:
                    return JSONResponse({"detail":"Envie o arquivo com tamanho informado.", "code":"length_required"}, 411)
                if content_length and (not content_length.isdigit() or int(content_length) > (1_200_000 if path.startswith("/api/system/installation-identity") else 180_000_000 if re.fullmatch(r"/api/companies/\d+/(imports/preview|module-imports/preview)", path) else 30_000_000)):
                    return JSONResponse({"detail": "Requisição excede o limite de tamanho.", "code": "request_too_large"}, 413)
                origin = request.headers.get("origin")
                if origin and urlsplit(origin).netloc != request.headers.get("host"):
                    return JSONResponse({"detail": "Origem da requisição não autorizada.", "code": "invalid_origin"}, 403)
                if request.headers.get("sec-fetch-site") == "cross-site":
                    return JSONResponse({"detail": "Origem da requisição não autorizada.", "code": "invalid_origin"}, 403)
            token = request.cookies.get(COOKIE, "")
            # A matriz completa pertence à apresentação da sessão. Cada rota
            # continua autorizada no banco, inclusive depois de revogações.
            session = await run_in_threadpool(core.session, token, include_permissions=path == '/api/session')
            request.state.session = session
            request.state.token = token
            if path not in public:
                if not session["authenticated"]:
                    return JSONResponse({"detail": "Entre no aplicativo para acessar os dados.", "code": "unauthenticated"}, 401)
                match_permission = re.match(r"^/api/companies/(\d+)(?:/|$)", path)
                permission_cid = int(match_permission.group(1)) if match_permission else None
                from .permissions import route_policy
                payload = {}
                if mutating and 'application/json' in request.headers.get('content-type', ''):
                    try:
                        parsed = await request.json()
                        payload = parsed if isinstance(parsed, dict) else {}
                    except ValueError:
                        pass
                if path=='/api/templates' and mutating and payload.get('source_company_id')!=session['active_company_id']:
                    return JSONResponse({'detail':'Ative a empresa de origem antes de criar o modelo.','code':'stale_context'},409)
                routine, action, privileged = route_policy(path, method, request.query_params, payload, session)
                if permission_cid is None and routine:
                    permission_cid = session['active_company_id']
                if routine and permission_cid is None and not (routine=='lookup' and session['user']['role']=='admin'):
                    return JSONResponse({'detail':'Ative uma empresa antes de acessar esta rotina.','code':'no_company'},409)
                from .tool_access import read_only_route
                writing = mutating and path not in {'/api/context', '/api/logout'} and path not in ACCOUNT_ROUTES and not read_only_route(path, method)
                try:
                    await run_in_threadpool(core.authorize, session['user'], permission_cid, writing, privileged, routine, action or 'read')
                except DomainError as exc:
                    return JSONResponse({'detail': exc.detail, 'code': exc.code}, exc.status)
                if re.match(r'^/api/companies/\d+/product-analysis(?:/|$)',path) and permission_cid!=session['active_company_id']:
                    return JSONResponse({'detail':'Ative a empresa desta análise antes de consultar seus dados.','code':'stale_context'},409)
                if mutating:
                    csrf = request.headers.get("x-csrf-token", "")
                    if not csrf or not hmac.compare_digest(csrf, session["csrf_token"]):
                        return JSONResponse({"detail": "Confirmação de sessão inválida. Atualize a página.", "code": "invalid_csrf"}, 403)
                    expected = {"token_hash": digest(token.encode()), "user_id": session["user"]["id"], "write": writing, "admin": privileged, "permission_company_id": permission_cid, "routine": routine, "action": action or 'read'}
                    match = re.match(r"^/api/companies/(\d+)/", path)
                    # Company administration targets the opened registration, not movements.
                    # Permissions are still revalidated for that exact company in the transaction.
                    if match and not re.fullmatch(r"/api/companies/\d+/(?:assisted/(?:settings|ibs/settings|cbs/enable)|reception-settings|reception-credential|operational-settings(?:/(?:templates|apply-template))?|accounting-settings(?:/(?:plans/\d+/preview|previews/\d+/confirm|detach|plan-manager(?:/drafts(?:/[a-f0-9]{32}(?:/accounts(?:/[^/]+)?|/publish)?)?)?))?)", path):
                        cid = int(match.group(1))
                        if session["active_company_id"] != cid:
                            return JSONResponse({"detail": "A empresa ativa mudou. Reabra o lançamento no contexto correto.", "code": "stale_context"}, 409)
                        for header, value in [('x-company-id',str(cid)),('x-year',session['period'][:4]),('x-module',session.get('module','fiscal'))]:
                            if request.headers.get(header) and request.headers[header] != value:
                                return JSONResponse({'detail':'O contexto mudou. Reabra a operação na empresa, módulo e competência apresentados.','code':'stale_context'},409)
                        expected.update(company_id=cid, period=session["period"], year=session["period"][:4], module=session.get('module','fiscal'))
                    ctx_token = request_context.set(expected)
                else:
                    ctx_token = request_context.set({"token_hash":digest(token.encode()),"user_id":session["user"]["id"],"write":False,"permission_company_id":permission_cid,"routine":routine,"action":action or "read"})
        try:
            response = await call_next(request)
        finally:
            if ctx_token is not None:
                request_context.reset(ctx_token)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        # A prévia do Auditor pode ser enquadrada somente pela própria aplicação.
        # Autorização, empresa e exercício já foram validados antes da resposta.
        audit_pdf = (response.status_code == 200
            and bool(re.fullmatch(r'/api/companies/\d+/auditor/jobs/\d+/(report|files)', path))
            and response.headers.get('content-type', '').startswith('application/pdf')
            and response.headers.get('content-disposition', '').startswith('inline;'))
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if audit_pdf else "DENY"
        ancestors = "'self'" if audit_pdf else "'none'"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors " + ancestors
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def actor(request):
        return request.state.session["user"]["username"]

    def active_period(request, supplied=None):
        return check_period(request, supplied or request.state.session["period"])

    def check_period(request, competence):
        competence = period(competence)
        if competence[:4] != request.state.session["period"][:4]:
            raise DomainError("A data de escrituração pertence a outro exercício. Selecione o ano correto e reabra a operação.", 409, "stale_context")
        return competence

    from .service_api import register as register_services
    register_services(application,core,actor,check_period)
    from .reception_api import register as register_reception
    register_reception(application,core,actor,check_period)
    from .assistant_core import register as register_assistant
    register_assistant(application, core)
    async def unavailable_operator():
        return None
    application.state.assistant_operator_worker = unavailable_operator
    try:
        from .assistant_operator import register as register_operator
        register_operator(application, core)
    except Exception:
        # A missing/incompatible optional operator package must not disable the ERP.
        application.state.assistant_operator_error = 'package_unavailable'
    from .assisted_api import register as register_assisted
    register_assisted(application,core,actor,check_period)

    def check_date(request, value, label="Data"):
        check_period(request, iso_date(value, label)[:7])

    def check_document_period(request, cid, item_id):
        with database.read() as conn:
            doc = select_one(conn, "documents", cid, item_id)
            check_period(request, doc["period"])

    def login_response(request, token):
        old = request.cookies.get(COOKIE)
        if old and old != token:
            core.logout(old)
        return session_cookie(request, token, core.session(token))

    def session_cookie(request, token, data):
        response = JSONResponse(data | {"assistant_enabled": application.state.assistant_enabled})
        response.set_cookie(COOKIE, token, max_age=43200, httponly=True, secure=request.url.scheme == "https" or os.environ.get("ESCRITURA_COOKIE_SECURE") == "1", samesite="strict", path="/")
        return response

    @application.get("/api/health")
    def health():
        with database.read() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ok", "version": __version__, "demo": demo}

    @application.get("/api/session")
    def session(request: Request):
        return request.state.session | {"assistant_enabled": application.state.assistant_enabled}

    @application.post("/api/setup")
    def setup(request: Request, payload: dict[str, Any] = Body(...)):
        return login_response(request, core.setup(payload))

    @application.post("/api/login")
    def login(request: Request, payload: dict[str, Any] = Body(...)):
        remote = request.client.host if request.client else "local"
        result = core.login(payload, remote)
        if isinstance(result, dict):
            # Do not carry an unrelated, pre-existing session through a new login.
            old = request.cookies.get(COOKIE)
            if old:
                core.logout(old)
            response = JSONResponse(result, status_code=202)
            response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
            return response
        return login_response(request, result)

    @application.post(MFA_LOGIN)
    def verify_login_mfa(request: Request, payload: dict[str, Any] = Body(...)):
        return login_response(request, web_mfa.finish_login(payload))

    @application.get(MFA_ACCOUNT)
    def account_mfa(request: Request):
        return web_mfa.status(request.state.session["user"]["id"])

    @application.post(MFA_ACCOUNT + "/enroll")
    def enroll_mfa(request: Request, payload: dict[str, Any] = Body(...)):
        return web_mfa.enroll(request.state.session["user"]["id"], request.state.token, payload)

    @application.post(MFA_ACCOUNT + "/confirm")
    def confirm_mfa(request: Request, payload: dict[str, Any] = Body(...)):
        token, data = web_mfa.confirm(request.state.session["user"]["id"], request.state.token, payload)
        return session_cookie(request, token, data)

    @application.post(MFA_ACCOUNT + "/disable")
    def disable_mfa(request: Request, payload: dict[str, Any] = Body(...)):
        token, data = web_mfa.disable(request.state.session["user"]["id"], request.state.token, payload)
        return session_cookie(request, token, data)

    @application.post("/api/demo-login")
    def demo_login(request: Request):
        return login_response(request, core.demo_login())

    @application.post("/api/logout")
    def logout(request: Request):
        core.logout(request.state.token)
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @application.post("/api/context")
    def context(request: Request, payload: dict[str, Any] = Body(...)):
        core.authorize(request.state.session["user"], payload.get("company_id"))
        return core.context(request.state.token, payload)

    @application.get("/api/companies")
    def companies(request: Request):
        all_companies = core.companies()
        if request.state.session['user']['role'] == 'admin':
            return all_companies
        allowed = set(core.allowed_companies(request.state.session['user']['id']))
        from .permissions import decision
        with database.read() as conn:
            return [c|{'can_edit':decision(conn,request.state.session['user']['id'],c['id'],'system.companies','edit')['allowed']} for c in all_companies if c['id'] in allowed]

    @application.post("/api/companies", status_code=201)
    def create_company(request: Request, payload: dict[str, Any] = Body(...)):
        return core.create_company(payload, actor(request))

    @application.put("/api/companies/{cid}")
    def update_company(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.update_company(cid, payload, actor(request))

    @application.get("/api/companies/{cid}/accounts")
    def accounts(cid: int, page: int | None = None, per_page: int = 50, search: str = ''):
        return core.accounts(cid, page=page, per_page=per_page, search=search)

    @application.post("/api/companies/{cid}/accounts", status_code=201)
    def create_account(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_account(cid, payload, actor(request))

    @application.put("/api/companies/{cid}/accounts/{item_id}")
    def update_account(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_account(cid, payload, actor(request), item_id)

    @application.get("/api/companies/{cid}/cost-centers")
    def cost_centers(cid: int):
        return core.cost_centers(cid)

    @application.post("/api/companies/{cid}/cost-centers", status_code=201)
    def create_cost_center(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_cost_center(cid, payload, actor(request))

    @application.put("/api/companies/{cid}/cost-centers/{item_id}")
    def update_cost_center(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_cost_center(cid, payload, actor(request), item_id)

    @application.get("/api/companies/{cid}/journals")
    def journals(cid: int, request: Request, period: str | None = None, year: int | None = None):
        if year:
            check_period(request,f'{year:04d}-01')
            return core.journals(cid, year=year)
        return core.journals(cid, active_period(request, period))

    @application.post("/api/companies/{cid}/journals", status_code=201)
    def create_journal(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_date(request, payload.get("date"))
        return core.create_journal(cid, payload, actor(request))

    @application.post("/api/companies/{cid}/journals/{item_id}/reverse")
    def reverse_journal(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_date(request, payload.get("date"))
        return core.reverse_journal(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/documents")
    def documents(cid: int, request: Request, period: str | None = None, year: int | None = None, goods_only: bool = False):
        if year:
            check_period(request,f'{year:04d}-01')
            return core.documents(cid, year=year, goods_only=goods_only)
        return core.documents(cid, active_period(request, period), goods_only=goods_only)

    @application.post("/api/companies/{cid}/documents", status_code=201)
    def create_document(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_date(request, payload.get("posting_date"), "Escrituração")
        return core.create_document(cid, payload, actor(request))

    @application.put("/api/companies/{cid}/documents/{item_id}")
    def update_document(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        if payload.get("posting_date"):
            check_date(request, payload["posting_date"], "Escrituração")
        else:
            check_document_period(request, cid, item_id)
        return core.update_document(cid, item_id, payload, actor(request))

    @application.post("/api/companies/{cid}/documents/{item_id}/review")
    def review_document(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_document_period(request, cid, item_id)
        return core.review_document(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/journal-participants")
    def journal_participants(cid: int):
        with core.db.read() as conn:
            return [dict(r) for r in conn.execute("SELECT id,code,name,tax_id FROM masters WHERE company_id=? AND kind='participant' AND active=1 ORDER BY code,id", (cid,))]

    @application.post("/api/companies/{cid}/documents/{item_id}/account")
    def account_document(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_document_period(request, cid, item_id)
        return core.account_document(cid, item_id, payload, actor(request))

    @application.post("/api/companies/{cid}/documents/{item_id}/book")
    def book_document(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_document_period(request, cid, item_id)
        return core.book_document(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/titles")
    def titles(cid: int, kind: str | None = None):
        return core.titles(cid, kind)

    @application.post("/api/companies/{cid}/titles", status_code=201)
    def create_title(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_date(request,payload.get("issue_date"),"Emissão do título")
        return core.create_title(cid, payload, actor(request))

    @application.post("/api/companies/{cid}/titles/{item_id}/settle")
    def settle_title(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_date(request, payload.get("date"), "Baixa financeira")
        return core.settle_title(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/banks")
    def banks(cid: int, request: Request, period: str | None = None):
        return core.banks(cid, active_period(request, period))

    @application.get("/api/companies/{cid}/banks/{item_id}/suggestions")
    def bank_suggestions(cid: int, item_id: int):
        return core.bank_suggestions(cid, item_id)

    @application.post("/api/companies/{cid}/banks/{item_id}/reconcile")
    def reconcile(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        with database.read() as conn:check_date(request,select_one(conn,"bank_transactions",cid,item_id)["date"])
        return core.reconcile(cid, item_id, payload, actor(request))

    @application.post("/api/companies/{cid}/banks/{item_id}/unreconcile")
    def unreconcile(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        with database.read() as conn:check_date(request,select_one(conn,"bank_transactions",cid,item_id)["date"])
        return core.unreconcile(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/catalogs")
    def catalogs(cid: int, kind: str | None = None):
        return core.catalogs(cid, kind)

    @application.post("/api/companies/{cid}/catalogs", status_code=201)
    def create_catalog(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_catalog(cid, payload, actor(request))

    @application.put("/api/companies/{cid}/catalogs/{item_id}")
    def update_catalog(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_catalog(cid, payload, actor(request), item_id)

    @application.delete("/api/companies/{cid}/catalogs/{item_id}")
    def delete_catalog(cid: int, item_id: int, version: int, request: Request):
        return core.save_catalog(cid, {"version": version, "active": False}, actor(request), item_id)

    @application.get("/api/companies/{cid}/rules")
    def rules(cid: int):
        return core.rules(cid)

    @application.get("/api/companies/{cid}/rules/{item_id}/versions")
    def rule_versions(cid: int, item_id: int):
        return core.rule_versions(cid, item_id)

    @application.post("/api/companies/{cid}/rules", status_code=201)
    def create_rule(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_rule(cid, payload, actor(request))

    @application.put("/api/companies/{cid}/rules/{item_id}")
    def update_rule(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.save_rule(cid, payload, actor(request), item_id)

    @application.delete("/api/companies/{cid}/rules/{item_id}")
    def delete_rule(cid: int, item_id: int, version: int, request: Request):
        return core.save_rule(cid, {"version": version, "active": False}, actor(request), item_id)

    @application.post("/api/companies/{cid}/rules/{item_id}/simulate")
    def simulate_rule(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.simulate_rule(cid, item_id, payload, actor(request))

    @application.get("/api/templates")
    def templates(request: Request):
        allowed = {c['id'] for c in companies(request)}
        return [t for t in core.templates() if t['source_company_id'] in allowed]

    @application.post("/api/templates", status_code=201)
    def create_template(request: Request, payload: dict[str, Any] = Body(...)):
        if payload.get("source_company_id") != request.state.session["active_company_id"]:
            raise DomainError("Ative a empresa de origem para salvar seu modelo.", 409, "stale_context")
        return core.create_template(payload, actor(request))

    @application.post("/api/companies/{cid}/templates/{item_id}/apply")
    def apply_template(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        visible = {t['id'] for t in templates(request)}
        if item_id not in visible:
            raise DomainError('Modelo não disponível para este usuário.', 403, 'forbidden')
        return core.apply_template(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/imports")
    def imports(cid: int):
        return core.imports(cid)

    @application.post("/api/companies/{cid}/imports/preview")
    def preview_import(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        check_period(request, payload.get("period"))
        origin=payload.get("origin","api")
        if origin not in ("api","xml"): raise DomainError("Origem da importação inválida.")
        return core.preview_import(cid, payload, actor(request), service_origin=origin)

    @application.get("/api/companies/{cid}/imports/{item_id}")
    def import_detail(cid: int, item_id: int):
        return core.import_detail(cid, item_id)

    @application.post("/api/companies/{cid}/imports/{item_id}/confirm")
    def confirm_import(cid: int, item_id: int, request: Request, payload: dict[str, Any] = Body(...)):
        with database.read() as conn:
            batch = select_one(conn, "imports", cid, item_id)
            check_period(request, batch["period"])
        return core.confirm_import(cid, item_id, payload, actor(request))

    @application.get("/api/companies/{cid}/periods")
    def periods(cid: int, request: Request, period: str | None = None):
        return core.periods(cid, active_period(request, period))

    @application.post("/api/companies/{cid}/periods/close")
    def close_period(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.set_period(cid, payload, actor(request), True)

    @application.post("/api/companies/{cid}/periods/reopen")
    def reopen_period(cid: int, request: Request, payload: dict[str, Any] = Body(...)):
        return core.set_period(cid, payload, actor(request), False)

    @application.get("/api/companies/{cid}/reports/{kind}")
    def report(cid: int, kind: str, request: Request, period: str | None = None, account_id: int | None = None, cost_center_id: int | None = None):
        return core.report(cid, kind, active_period(request, period), account_id, cost_center_id)

    @application.get("/api/companies/{cid}/dashboard")
    def dashboard(cid: int, request: Request, period: str | None = None):
        result = core.dashboard(cid, active_period(request, period))
        from .permissions import decision
        with database.read() as conn:
            for key,routine in [('documents','fiscal.documents'),('accounting','accounting.journals'),('financial','financial.titles'),('reconciliation','financial.reconciliation')]:
                if not decision(conn,request.state.session['user']['id'],cid,routine,'read')['allowed']:
                    result[key] = {k:0 for k in result[key]} | {'restricted':True}
        return result

    @application.get("/api/companies/{cid}/audit")
    def audit_entries(cid: int, limit: int = 100):
        return core.audit(cid, limit)

    from .prosoft_balances import register_prosoft_balance_routes
    register_prosoft_balance_routes(application, core, check_period)

    from .sped_generator.api import register_sped_generator_routes
    register_sped_generator_routes(application, core, check_period)
    from .sped_generator.ecf_references import register_ecf_reference_routes
    register_ecf_reference_routes(application)
    from .sped_generator.ecf_charts import register_chart_routes
    register_chart_routes(application)
    from .business_api import register_business_routes
    register_business_routes(application, core, database, actor, check_date, check_period)
    from .management_api import register_management_routes
    register_management_routes(application, core, database, actor)

    from .evolution_api import register_evolution_routes
    register_evolution_routes(application,core,database,actor,check_period)

    @application.get("/{resource_path:path}")
    def frontend_asset(resource_path: str):
        if resource_path.startswith(("api/", "ferramentas/")):
            return JSONResponse({"detail": "Recurso não encontrado.", "code": "not_found"}, status_code=404)
        target = (frontend / resource_path).resolve()
        if target.is_relative_to(frontend.resolve()) and target.is_file():
            pwa_type = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript", "offline.html": "text/html"}.get(resource_path)
            if pwa_type:
                return FileResponse(target, media_type=pwa_type, headers={"Cache-Control": "no-cache"})
            return FileResponse(target)
        if resource_path and Path(resource_path).suffix:
            return JSONResponse({"detail": "Arquivo não encontrado."}, status_code=404)
        index = frontend / "index.html"
        if index.is_file():
            return branded_html(index, database)
        return JSONResponse({"detail": "Interface ainda não compilada. Execute o build do frontend conforme README.", "version": __version__}, status_code=503)

    return application


app = create_app()
