"""Private per-installation state, optimistic revisions and durable queue leases.

This SQLite database is not a business database. Native effects and their atomic
receipts belong to the host. A shared-volume multi-replica deployment is not claimed.
"""
from __future__ import annotations
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from uuid import uuid4

from .contracts import Context, Fault, canonical, fingerprint

KINDS = {'conversation', 'message', 'attachment', 'operation', 'monitor', 'notification', 'policy', 'plan', 'artifact', 'turn'}


class Store:
    def __init__(self, root: str | Path, application: str):
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / 'assistant.sqlite'
        self.application = application
        with self.transaction() as conn:
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if version not in {0, 1}:
                raise Fault('state_version', 'Estado do assistente requer uma versão compatível do pacote.', 503)
            schema = '''
                CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS objects(
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner TEXT NOT NULL, scope TEXT NOT NULL,
                    body TEXT NOT NULL, private TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT '',
                    revision INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL,
                    dedupe TEXT, lease TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS objects_scope ON objects(scope,kind,created_at);
                CREATE INDEX IF NOT EXISTS objects_queue ON objects(kind,state,lease_until);
                CREATE UNIQUE INDEX IF NOT EXISTS objects_dedupe ON objects(scope,kind,dedupe) WHERE dedupe IS NOT NULL;
                CREATE TABLE IF NOT EXISTS events(
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, operation_id TEXT NOT NULL,
                    owner TEXT NOT NULL, scope TEXT NOT NULL, event TEXT NOT NULL,
                    detail TEXT NOT NULL, created_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS events_scope ON events(scope,operation_id,sequence);
            '''
            # executescript implicitly commits in sqlite3; keep schema and identity atomic.
            for statement in schema.split(';'):
                if statement.strip():
                    conn.execute(statement)
            conn.execute('INSERT OR IGNORE INTO metadata(key,value) VALUES(?,?)', ('installation', str(uuid4())))
            conn.execute('INSERT OR IGNORE INTO metadata(key,value) VALUES(?,?)', ('application', application))
            metadata = dict(conn.execute('SELECT key,value FROM metadata'))
            if metadata['application'] != application:
                raise Fault('installation_mismatch', 'Estado pertence a outro produto.', 503)
            self.installation = metadata['installation']
            conn.execute('PRAGMA user_version=1')
        if os.name != 'nt':
            self.path.chmod(0o600)

    @contextmanager
    def transaction(self):
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=20)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('PRAGMA busy_timeout=20000')
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA synchronous=FULL')
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def check(self, context: Context):
        if context.application != self.application or context.installation != self.installation:
            raise Fault('installation_mismatch', 'Contexto de outra aplicação ou instalação.', 403)

    @staticmethod
    def view(row):
        if row is None:
            raise Fault('private_not_found', 'Registro não encontrado neste usuário e contexto.', 404)
        return {**json.loads(row['body']), 'id': row['id'], 'revision': row['revision'],
                'created_at': row['created_at'], 'updated_at': row['updated_at'], 'status': row['state']}

    def owned(self, conn, context, kind, ident):
        self.check(context)
        if kind not in KINDS:
            raise ValueError('Unknown private object kind')
        row = conn.execute('SELECT * FROM objects WHERE id=? AND kind=? AND owner=? AND scope=?',
                           (ident, kind, context.owner, context.scope)).fetchone()
        if row is None:
            raise Fault('private_not_found', 'Registro não encontrado neste usuário e contexto.', 404)
        return row

    def get(self, context, kind, ident):
        with self.transaction() as conn:
            return self.view(self.owned(conn, context, kind, ident))

    def private(self, context, kind, ident):
        with self.transaction() as conn:
            return json.loads(self.owned(conn, context, kind, ident)['private'])

    def list(self, context, kind, *, limit=100, before=None):
        self.check(context)
        if kind not in KINDS or not 1 <= limit <= 200:
            raise ValueError('Invalid listing')
        with self.transaction() as conn:
            rows = conn.execute('''SELECT * FROM objects WHERE scope=? AND owner=? AND kind=?
                AND created_at<? ORDER BY created_at DESC,id DESC LIMIT ?''',
                (context.scope, context.owner, kind, before or time.time()+1, limit)).fetchall()
            return [self.view(row) for row in rows]

    def create(self, context, kind, body, *, status='', ident=None, dedupe=None, private=None):
        self.check(context)
        if kind not in KINDS or len(canonical(body).encode()) > 1_000_000:
            raise Fault('private_size', 'Conteúdo privado acima do limite; use um artefato.', 413)
        ident, clock = ident or str(uuid4()), time.time()
        with self.transaction() as conn:
            if body.get('conversation'):
                self.owned(conn, context, 'conversation', body['conversation'])
            if dedupe:
                previous = conn.execute('SELECT * FROM objects WHERE scope=? AND owner=? AND kind=? AND dedupe=?',
                                        (context.scope, context.owner, kind, dedupe)).fetchone()
                if previous:
                    return self.view(previous)
            conn.execute('''INSERT INTO objects(id,kind,owner,scope,body,private,state,created_at,updated_at,dedupe)
                VALUES(?,?,?,?,?,?,?,?,?,?)''', (ident, kind, context.owner, context.scope, canonical(body),
                canonical(private or {}), status, clock, clock, dedupe))
            return self.view(self.owned(conn, context, kind, ident))

    def change(self, context, kind, ident, expected_revision, update, *, event=None):
        with self.transaction() as conn:
            row = self.owned(conn, context, kind, ident)
            if row['revision'] != expected_revision:
                raise Fault('revision_conflict', 'O registro mudou. Confira a versão atual.')
            body, private = json.loads(row['body']), json.loads(row['private'])
            status = update(body, private, row['state'])
            if len(canonical(body).encode()) > 1_000_000:
                raise Fault('private_size', 'Resposta acima do limite; gere um artefato.', 413)
            conn.execute('''UPDATE objects SET body=?,private=?,state=?,revision=revision+1,updated_at=? WHERE id=?''',
                         (canonical(body), canonical(private), status, time.time(), ident))
            if event:
                self.event(conn, context, ident, event, {'revision': expected_revision+1})
            return self.view(self.owned(conn, context, kind, ident))

    def event(self, conn, context, ident, event, detail):
        # Never include input, extracted text, credentials or native records in audit metadata.
        permitted = {'revision', 'operation', 'result_id', 'count', 'code', 'requested_by', 'approved_by'}
        if set(detail) - permitted:
            raise ValueError('Private content is not allowed in event metadata')
        conn.execute('INSERT INTO events(operation_id,owner,scope,event,detail,created_at) VALUES(?,?,?,?,?,?)',
                     (ident, context.owner, context.scope, event, canonical(detail), time.time()))

    def events(self, context, ident):
        with self.transaction() as conn:
            self.owned(conn, context, 'operation', ident)
            return [dict(row) | {'detail': json.loads(row['detail'])} for row in conn.execute(
                'SELECT sequence,event,detail,created_at FROM events WHERE operation_id=? AND owner=? AND scope=? ORDER BY sequence',
                (ident, context.owner, context.scope))]

    def claim(self, *, lease_seconds=90, ident=None):
        """Internal worker API, never exposed as a user listing."""
        clock, lease = time.time(), secrets.token_urlsafe(32)
        with self.transaction() as conn:
            row = conn.execute('''SELECT * FROM objects WHERE kind='operation' AND (? IS NULL OR id=?) AND
                (state='queued' OR (state='executing' AND lease_until<?)) ORDER BY created_at,id LIMIT 1''', (ident, ident, clock)).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE objects SET state='executing',lease=?,lease_until=?,attempts=attempts+1,revision=revision+1,updated_at=? WHERE id=?",
                         (lease, clock+lease_seconds, clock, row['id']))
            return self.view(conn.execute('SELECT * FROM objects WHERE id=?', (row['id'],)).fetchone()) | {
                '_lease': lease, '_private': json.loads(row['private']), '_recovering': row['state'] == 'executing'}

    def finish(self, context, ident, lease, status, result=None, error=None):
        with self.transaction() as conn:
            row = self.owned(conn, context, 'operation', ident)
            if row['state'] != 'executing' or row['lease'] != lease:
                return False
            body = json.loads(row['body'])
            body.update(result=result, error=error)
            if len(canonical(body).encode()) > 1_000_000:
                raise Fault('private_size', 'Resposta acima do limite; gere um artefato.', 413)
            conn.execute('''UPDATE objects SET body=?,state=?,lease=NULL,lease_until=NULL,
                revision=revision+1,updated_at=? WHERE id=?''', (canonical(body), status, time.time(), ident))
            self.event(conn, context, ident, status, {'operation': body['operation'], **({'code': error['code']} if error else {})})
            return True

    def delete_conversation(self, context, ident, revision):
        with self.transaction() as conn:
            row = self.owned(conn, context, 'conversation', ident)
            if row['revision'] != revision:
                raise Fault('revision_conflict', 'Conversa alterada. Recarregue.')
            active = conn.execute("""SELECT 1 FROM objects WHERE scope=? AND owner=?
                AND json_extract(body,'$.conversation')=? AND
                ((kind='operation' AND state IN ('queued','executing')) OR
                 (kind='turn' AND state IN ('queued','running')) OR
                 (kind='monitor' AND state='active') OR
                 (kind='plan' AND state='running' AND updated_at>strftime('%s','now')-300)) LIMIT 1""",
                (context.scope, context.owner, ident)).fetchone()
            if active:
                raise Fault('conversation_busy', 'Pause ou conclua as tarefas antes de excluir a conversa.')
            keys = [json.loads(item['private']).get('key') for item in conn.execute(
                "SELECT private FROM objects WHERE scope=? AND owner=? AND json_extract(body,'$.conversation')=? AND kind IN ('attachment','artifact')",
                (context.scope, context.owner, ident))]
            # Native business records/receipts are deliberately untouched.
            conn.execute("DELETE FROM events WHERE owner=? AND scope=? AND operation_id IN (SELECT id FROM objects WHERE owner=? AND scope=? AND json_extract(body,'$.conversation')=?)",
                         (context.owner, context.scope, context.owner, context.scope, ident))
            conn.execute("DELETE FROM objects WHERE scope=? AND owner=? AND (id=? OR json_extract(body,'$.conversation')=?)",
                         (context.scope, context.owner, ident, ident))
            return [key for key in keys if key]

    def backup(self, destination):
        with sqlite3.connect(self.path) as source, sqlite3.connect(destination) as target:
            source.backup(target)
