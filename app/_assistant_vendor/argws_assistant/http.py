"""Same-origin API mounted by a native host. Native authentication is mandatory."""
from __future__ import annotations
import asyncio
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request, UploadFile, File, Form, Query
from fastapi.responses import JSONResponse, Response, FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool

from .contracts import Fault
from .engine import Engine


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Message(Input):
    text: str = Field(min_length=1, max_length=8000)
    attachments: list[str] = Field(default_factory=list, max_length=100)
    client_key: str | None = Field(default=None, pattern=r'^[A-Za-z0-9_-]{8,100}$')
    share_data: StrictBool = False

class Prepare(Input):
    operation: str = Field(min_length=2, max_length=160)
    arguments: dict
    client_key: str = Field(pattern=r'^[A-Za-z0-9_-]{8,100}$')

class Approval(Input):
    revision: int = Field(strict=True, ge=1)
    preview_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirmed: StrictBool
    reason: str = Field(min_length=3, max_length=1000)

class Control(Input):
    revision: int = Field(strict=True, ge=1)
    action: str

class Analysis(Input):
    ids: list[UUID] = Field(min_length=1, max_length=100)

class DeleteConversation(Input):
    id: UUID
    revision: int = Field(strict=True, ge=1)
    confirmed: StrictBool

class DataSharing(DeleteConversation):
    enabled: StrictBool

class Monitor(Input):
    operation: str
    arguments: dict
    interval_seconds: int = Field(strict=True, ge=60, le=604800)
    timezone: str = Field(min_length=1, max_length=80)
    condition: dict
    title: str = Field(min_length=3, max_length=160)


def install(app, prefix, resolve_request, store_and_resolver):
    """resolve_request authenticates on EVERY route, including downloads and status.

    It returns (Engine, Context). No client-supplied identity is trusted by this API.
    The host owns original storage, parsers, OCR and authorized native links.
    """
    router = APIRouter(prefix=prefix, tags=['Assistente integrado'])

    @app.exception_handler(Fault)
    async def fault_handler(request, error):
        return JSONResponse({'detail': error.detail, 'code': error.code}, status_code=error.status,
                            headers={'Cache-Control': 'no-store'})

    @router.get('/catalog')
    def catalog(request: Request):
        engine, context = resolve_request(request)
        return engine.catalog(context)

    def administrator(request):
        engine, context = resolve_request(request)
        engine.check(context)
        if not getattr(engine.host, 'can_configure_ai', lambda _c: False)(context):
            raise Fault('forbidden', 'Somente a administração pode configurar a IA.', 403)
        return engine.host.ai

    @router.get('/settings')
    def ai_settings(request: Request):
        return administrator(request).settings()

    @router.put('/settings')
    def configure_ai(data: dict, request: Request):
        return administrator(request).configure(data)

    @router.post('/models')
    def ai_models(data: dict, request: Request):
        return JSONResponse(administrator(request).models(data), headers={'Cache-Control': 'no-store'})

    @router.get('/conversation')
    def conversation(request: Request, response: Response):
        response.headers['Cache-Control'] = 'no-store'
        engine, context = resolve_request(request)
        current = engine.conversation(context)
        consent = current.get('data_sharing', {})
        try:
            config = engine.host.ai.settings() if getattr(engine.host, 'ai', None) else {}
        except Fault:
            config = {}
        sharing = bool(config.get('allow_data') and consent.get('enabled')
                       and consent.get('configuration_revision') == config.get('revision'))
        from .turns import Turns
        return {'conversation': current, 'data_sharing_active': sharing, 'messages': engine.list(context, 'message'),
                'ai': {key: config.get(key) for key in ('revision', 'enabled', 'configured', 'model', 'voice_enabled', 'allow_data')},
                'turns': Turns(engine).list(context),
                'operations': engine.list(context, 'operation'), 'attachments': engine.list(context, 'attachment'),
                'notifications': engine.list(context, 'notification')}

    @router.post('/conversation/delete')
    def delete_conversation(data: DeleteConversation, request: Request):
        engine, context = resolve_request(request)
        engine.check(context)
        if data.confirmed is not True:
            raise Fault('confirmation_required', 'Confirme a exclusão da conversa privada.', 422)
        engine.host.delete_conversation(context, str(data.id), data.revision)
        return {'deleted': True, 'native_records_changed': False}

    @router.put('/conversation/data-sharing')
    def data_sharing(data: DataSharing, request: Request):
        engine, context = resolve_request(request)
        return engine.set_data_sharing(context, str(data.id), data.revision, data.enabled, data.confirmed)

    @router.post('/messages')
    def message(data: Message, request: Request):
        engine, context = resolve_request(request)
        return engine.message(context, data.text, data.attachments, client_key=data.client_key, share_data=data.share_data)

    @router.post('/turns', status_code=202)
    def enqueue_message(data: Message, request: Request):
        from .turns import Turns
        engine, context = resolve_request(request)
        return Turns(engine).enqueue(context, data.text, data.attachments, client_key=data.client_key, share_data=data.share_data)

    @router.get('/turns/{ident}')
    async def live_turn(ident: UUID, request: Request, response: Response, after: int = Query(0, ge=0), wait: float = Query(0, ge=0, le=15)):
        response.headers['Cache-Control'] = 'no-store'
        from .turns import Turns, ACTIVE
        engine, context = await run_in_threadpool(resolve_request, request)
        turns = Turns(engine)
        row = await run_in_threadpool(turns.get, context, str(ident))
        deadline = asyncio.get_running_loop().time()+wait
        while row['revision'] <= after and row['status'] in ACTIVE and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(.2)
            if await request.is_disconnected():
                return Response(status_code=204)
            row = await run_in_threadpool(engine.store.get, context, 'turn', str(ident))
        # Revalidate identity, native record ACLs and consent before any content leaves.
        return await run_in_threadpool(turns.get, context, str(ident))

    @router.post('/turns/{ident}/cancel')
    def cancel_turn(ident: UUID, request: Request):
        from .turns import Turns
        engine, context = resolve_request(request)
        return Turns(engine).cancel(context, str(ident))

    @router.post('/transcriptions')
    async def transcribe(request: Request, file: UploadFile = File(...), confirmed: bool = Form(False)):
        engine, context = await run_in_threadpool(resolve_request, request)
        try:
            raw = await file.read(8_000_001)
            mime = file.content_type or ''
        finally:
            await file.close()
        engine.check(context)
        if getattr(engine.host, 'ai', None) is None:
            raise Fault('voice_unavailable', 'Transcrição indisponível neste adaptador.', 503)
        result = await run_in_threadpool(engine.host.ai.transcribe, raw, mime, confirmed=confirmed)
        engine.check(context)
        return result

    @router.post('/operations')
    def prepare(data: Prepare, request: Request):
        engine, context = resolve_request(request)
        return engine.prepare(context, data.operation, data.arguments, data.client_key)

    @router.get('/operations/{ident}')
    def operation(ident: UUID, request: Request):
        engine, context = resolve_request(request)
        return engine.get(context, 'operation', str(ident))

    @router.get('/operations/{ident}/events')
    def events(ident: UUID, request: Request):
        engine, context = resolve_request(request)
        engine.get(context, 'operation', str(ident))
        return {'items': engine.store.events(context, str(ident))}

    @router.post('/operations/{ident}/approve')
    def approve(ident: UUID, data: Approval, request: Request):
        engine, context = resolve_request(request)
        return engine.approve(context, str(ident), data.revision, data.preview_hash, data.confirmed, data.reason)

    @router.post('/operations/{ident}/control')
    def control(ident: UUID, data: Control, request: Request):
        engine, context = resolve_request(request)
        if data.action == 'recover':
            return engine.recover(context, str(ident), data.revision)
        return engine.control(context, str(ident), data.revision, data.action)

    @router.post('/attachments')
    async def upload(request: Request, files: list[UploadFile] = File(...)):
        engine, context = await run_in_threadpool(resolve_request, request)
        from .attachments import MAX_BATCH_BYTES as MAX_BATCH, MAX_FILE_BYTES as MAX_FILE, MAX_FILES, unpack
        if len(files) > MAX_FILES:
            raise Fault('too_many_files', 'Envie até 100 arquivos por lote.', 413)
        total, incoming = 0, []
        try:
            for item in files:
                raw = await item.read(MAX_FILE+1)
                total += len(raw)
                if len(raw) > MAX_FILE or total > MAX_BATCH:
                    raise Fault('attachment_size', 'Lote ou arquivo acima do limite.', 413)
                incoming.append((item.filename or '', raw))
        finally:
            for item in files:
                await item.close()
        items, errors = await run_in_threadpool(unpack, incoming)
        saved = []
        for item in items:
            # The host validates native limits, permission, integrity and stores bytes.
            try:
                saved.append(await run_in_threadpool(engine.host.attach, context, item))
            except Fault as error:
                errors.append({'name': item.name, 'code': error.code, 'detail': error.detail})
        return {'items': saved, 'errors': errors, 'executed': False}

    @router.get('/monitors')
    def monitors(request: Request):
        engine, context = resolve_request(request)
        return {'items': engine.list(context, 'monitor')}

    @router.post('/monitors')
    def create_monitor(data: Monitor, request: Request):
        from .monitoring import Monitors
        engine, context = resolve_request(request)
        return Monitors(engine).create(context, data.operation, data.arguments, data.interval_seconds, data.timezone, data.condition, data.title)

    @router.post('/monitors/{ident}/control')
    def control_monitor(ident: UUID, data: Control, request: Request):
        from .monitoring import Monitors
        engine, context = resolve_request(request)
        return Monitors(engine).control(context, str(ident), data.revision, data.action)

    @router.post('/attachments/analyze')
    def analyze(data: Analysis, request: Request):
        engine, context = resolve_request(request)
        return engine.host.analyze(context, [str(ident) for ident in data.ids])

    @router.get('/attachments/{ident}/download')
    def attachment(ident: UUID, request: Request):
        engine, context = resolve_request(request)
        engine.get(context, 'attachment', str(ident))
        raw, mime, name = engine.host.download(context, str(ident), 'attachment')
        from urllib.parse import quote
        return Response(raw, media_type=mime, headers={'Content-Disposition': "attachment; filename*=UTF-8''"+quote(name),
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "sandbox; default-src 'none'"})

    @router.get('/artifacts/{ident}/download')
    def artifact(ident: UUID, request: Request):
        engine, context = resolve_request(request)
        engine.get(context, 'artifact', str(ident))
        raw, mime, name = engine.host.download(context, str(ident), 'artifact')
        from urllib.parse import quote
        return Response(raw, media_type=mime, headers={'Content-Disposition': "attachment; filename*=UTF-8''"+quote(name),
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    app.include_router(router)

    @app.get('/assistant-assets/{asset}', include_in_schema=False)
    def asset(asset: str):
        if asset not in {'operator.js', 'operator.css', 'launcher.js', 'settings.js'}:
            raise Fault('asset_missing', 'Recurso não encontrado.', 404)
        from .gateway import KEY_PATH
        if KEY_PATH.parent.is_dir():
            from .gateway_client import Gateway
            try:
                store, _ = store_and_resolver()
                content = Gateway(store).request('/internal/assets/'+asset, binary=True)
                return Response(content, media_type='text/javascript' if asset.endswith('.js') else 'text/css',
                                headers={'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff'})
            except Fault:
                # Keep the avatar/error UI available when the service is down.
                # Inference never silently falls back to another provider.
                pass
        return FileResponse(Path(__file__).parent/'assets'/asset,
            media_type='text/javascript' if asset.endswith('.js') else 'text/css',
            headers={'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff'})

    async def work_commands():
        while True:
            try:
                store, resolve = await run_in_threadpool(store_and_resolver)
                worked = await run_in_threadpool(Engine.run_one, store, resolve)
                if not worked:
                    from .monitoring import Monitors
                    worked = await run_in_threadpool(Monitors.run_one, store, resolve)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Assistant unavailability cannot bring down the native application.
                worked = False
            await asyncio.sleep(.2 if worked else 2)

    async def work_chats():
        from .turns import Turns
        while True:
            try:
                store, resolve = await run_in_threadpool(store_and_resolver)
                worked = await run_in_threadpool(Turns.run_one, store, resolve)
            except asyncio.CancelledError:
                raise
            except Exception:
                worked = False
            await asyncio.sleep(.1 if worked else .3)

    async def worker():
        # Inference cannot hold up native operation/notification processing.
        tasks = [asyncio.create_task(work_commands()), asyncio.create_task(work_chats()), asyncio.create_task(work_chats())]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    return worker
