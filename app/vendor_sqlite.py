"""Serve the SQLite Web application for the instance's operational database."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from secrets import token_urlsafe
import sqlite3
import sys
from threading import Lock
from time import monotonic

from a2wsgi import WSGIMiddleware
from starlette.concurrency import run_in_threadpool


def sqlite_web(db):
    # sqlite-web keeps its Flask app and registered datasets at module scope.
    # Each Escritura instance gets its own namespace, including in tests.
    from sqlite_web import sqlite_web as upstream

    name = 'sqlite_web._escritura_' + token_urlsafe(12).replace('-', '_')
    spec = spec_from_file_location(name, upstream.__file__.removesuffix('c'))
    module = module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]

    def protect(database):
        from flask import has_request_context, request

        if not has_request_context() or request.endpoint == 'db_download':
            return
        connection = database.connection()
        connection.execute('PRAGMA query_only=ON')
        deadline = monotonic() + 10
        connection.set_progress_handler(lambda: monotonic() > deadline, 1000)

        def authorize(action, value, argument, _schema, _source):
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and argument in {'load_extension', 'readfile', 'writefile'}:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_PRAGMA and argument is not None and value not in {
                'table_info', 'table_xinfo', 'index_info', 'index_xinfo', 'index_list', 'foreign_key_list',
            }:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(authorize)

    # The vendor exposes the real schema in read-only mode. Changes to the
    # operational database still go through the Escritura's own workflows.
    path = str(Path(db.path).resolve())
    module.initialize_app([path], read_only=True, startup_hook=protect)
    module.app.config.update(SECRET_KEY=token_urlsafe(32), SESSION_COOKIE_PATH='/ferramentas/sqlite',
                             MAX_CONTENT_LENGTH=2 * 1024 * 1024)
    @module.app.after_request
    def integrate_page(response):
        if response.mimetype == 'text/html' and not response.direct_passthrough:
            from .vendor_consoles import navigation
            response.set_data(navigation(response.get_data()))
        return response

    return WSGIMiddleware(module.app, workers=4)


def register(application, db):
    if db.backend != 'sqlite' or application.state.demo:
        return
    lock = Lock()
    console = None

    def get_console():
        nonlocal console
        with lock:
            if console is None:
                console = sqlite_web(db)
            return console

    async def mounted_console(scope, receive, send):
        adapter = await run_in_threadpool(get_console)
        await adapter(scope, receive, send)

    application.mount('/ferramentas/sqlite', mounted_console, name='sqlite-web')
