"""Instance administration for the SQLite database actually opened by Escritura."""
from contextlib import closing
from datetime import date
from math import isfinite
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .core import DomainError, audit

ROOT = '/api/sqlite-manager'
ROW_LIMIT = 200
WRITES = {
    sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
}
SAFE = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE, sqlite3.SQLITE_FUNCTION}
PROTECTED = {'users', 'sessions', 'session_contexts', 'login_attempts', 'meta', 'audit',
             'stored_files', 'stored_file_tombstones'}


class Statement(BaseModel):
    sql: str = Field(min_length=1, max_length=64_000)
    write: bool = False
    confirmation: str = ''


def authorize_sql(write):
    def check(action, first, second, schema, source):
        if action == sqlite3.SQLITE_FUNCTION and (second or '').lower() in {'load_extension', 'readfile', 'writefile'}:
            return sqlite3.SQLITE_DENY
        if action in SAFE:
            return sqlite3.SQLITE_OK
        if write and action in WRITES and schema == 'main' and first not in PROTECTED and not first.startswith('sqlite_'):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    return check


def object_name(db, name):
    with db.read() as conn:
        found = conn.execute("SELECT name, type, sql FROM sqlite_schema WHERE name=? AND type IN ('table','view')",
                             (name,)).fetchone()
    if found is None or found['name'].startswith('sqlite_'):
        raise DomainError('Tabela ou visão não encontrada.', 404, 'sqlite_object')
    return dict(found)


def cell(value):
    if isinstance(value, bytes):
        return f'BLOB ({len(value)} bytes)'
    if isinstance(value, float) and not isfinite(value):
        return str(value)
    return value[:4096] + '…' if isinstance(value, str) and len(value) > 4096 else value


def query(conn, sql, write=False):
    until = monotonic() + 4
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
    conn.set_progress_handler(lambda: monotonic() > until, 1000)
    conn.set_authorizer(authorize_sql(write))
    try:
        cursor = conn.execute(sql)
        if cursor.description is None:
            return {'columns': [], 'rows': [], 'affected': cursor.rowcount, 'more': False}
        rows, size, more = [], 0, False
        for record in cursor:
            row = [cell(value) for value in record]
            size += sum(len(value.encode('utf-8')) if isinstance(value, str) else 20 for value in row)
            if len(rows) == ROW_LIMIT or size > 1024 * 1024:
                more = True
                break
            rows.append(row)
        return {'columns': [field[0] for field in cursor.description],
                'rows': rows, 'affected': None, 'more': more}
    except sqlite3.Error as error:
        raise DomainError(str(error), 422, 'sqlite_statement') from None
    finally:
        conn.set_authorizer(None)
        conn.set_progress_handler(None, 0)


def register(app, db):
    router = APIRouter(prefix=ROOT)

    def available():
        if db.backend != 'sqlite' or app.state.demo:
            raise DomainError('Ferramenta disponível para instalações SQLite.', 409, 'sqlite_unavailable')

    @router.get('/catalog')
    def catalog():
        available()
        with db.read() as conn:
            items = conn.execute("""SELECT name,type FROM sqlite_schema WHERE type IN ('table','view')
                                       AND name NOT GLOB 'sqlite_*' ORDER BY type,name""").fetchall()
            page_count = conn.execute('PRAGMA page_count').fetchone()[0]
            page_size = conn.execute('PRAGMA page_size').fetchone()[0]
        return {'objects': [dict(item) for item in items], 'filename': db.path.name,
                'bytes': page_count * page_size, 'version': sqlite3.sqlite_version}

    @router.get('/object')
    def describe(name: str):
        available()
        item = object_name(db, name)
        with db.read() as conn:
            columns = conn.execute('SELECT name,type,"notnull" AS required,pk FROM pragma_table_info(?)', (name,)).fetchall()
            indexes = conn.execute('SELECT name,"unique" FROM pragma_index_list(?)', (name,)).fetchall()
        return item | {'columns': [dict(c) for c in columns], 'indexes': [dict(i) for i in indexes]}

    @router.get('/data')
    def data(name: str, offset: int = 0):
        available()
        item = object_name(db, name)
        ident = '"' + item['name'].replace('"', '""') + '"'
        with db.read() as conn:
            keys = conn.execute('SELECT name FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk', (name,)).fetchall()
            order = ' ORDER BY ' + ','.join('"' + key['name'].replace('"', '""') + '"' for key in keys) if keys else ''
            return query(conn, f'SELECT * FROM {ident}{order} LIMIT {ROW_LIMIT+1} OFFSET {min(max(offset,0),1000000)}')

    @router.post('/query')
    def execute(request: Request, statement: Statement):
        available()
        if not statement.write:
            with db.read() as conn:
                conn.execute('PRAGMA query_only=ON')
                return query(conn, statement.sql)
        if statement.confirmation != db.path.name:
            raise DomainError('Confirme o nome do banco antes de executar uma alteração.', 422, 'sqlite_confirmation')
        actor = request.state.session['user']['username']
        with db.transaction() as conn:
            result = query(conn, statement.sql, write=True)
            audit(conn, None, actor, 'sql', 'sqlite_manager', db.path.name, {'affected': result['affected']})
            return result

    @router.get('/integrity')
    def integrity():
        available()
        with db.read() as conn:
            until = monotonic() + 8
            conn.set_progress_handler(lambda: monotonic() > until, 2500)
            try:
                return {'messages': [row[0] for row in conn.execute('PRAGMA quick_check(15)')]}
            except sqlite3.OperationalError:
                raise DomainError('A verificação excedeu o tempo disponível.', 408, 'sqlite_timeout') from None

    @router.get('/backup')
    def download():
        available()
        directory = TemporaryDirectory(prefix='.escritura-sqlite-', dir=db.data_dir)
        file = Path(directory.name) / 'backup.sqlite3'
        try:
            until = monotonic() + 60
            def progress(_status, _remaining, _total):
                if monotonic() > until:
                    raise DomainError('O tempo para gerar a cópia foi excedido.', 408, 'sqlite_timeout')
            with db.read() as source, closing(sqlite3.connect(file)) as target:
                source.backup(target, pages=128, progress=progress)
            return FileResponse(file, filename=f'escritura-{date.today()}.sqlite3',
                                media_type='application/octet-stream', headers={'Cache-Control': 'no-store'},
                                background=BackgroundTask(directory.cleanup))
        except BaseException:
            directory.cleanup()
            raise

    app.include_router(router)
