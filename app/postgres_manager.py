"""Administração do PostgreSQL com as permissões do operador conectado."""
from __future__ import annotations

from contextlib import contextmanager, suppress
from hashlib import sha256
from hmac import digest
import json
import os
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Form, Request, UploadFile
from pydantic import BaseModel, Field, SecretStr

from .core import DomainError, audit
from . import postgres_manager_transfer as transfer, tool_access

ROOT = '/api/postgres-manager'
SAFE_TRANSPORT = (
    'host', 'hostaddr', 'port', 'sslmode', 'sslrootcert', 'sslcrl',
    'sslcrldir', 'sslsni', 'gssencmode', 'channel_binding', 'target_session_attrs',
)
UNSAFE_CONSOLE_ROLES = ('pg_execute_server_program', 'pg_read_server_files', 'pg_write_server_files',
                        'pg_read_all_data', 'pg_write_all_data')
Identifier = Annotated[str, Field(min_length=1, max_length=63)]
MAX_RESULT_BYTES = 2_000_000
MAX_CELL_BYTES = 8_192


class Credentials(BaseModel):
    username: Identifier
    password: SecretStr = Field(max_length=1_024)


class Target(BaseModel):
    database: Identifier


class DatabaseCompany(Target):
    company_id: int | None = Field(default=None, gt=0)


class SchemaTarget(Target):
    schema_name: Identifier


class ObjectTarget(SchemaTarget):
    oid: int = Field(gt=0, le=4_294_967_295)
    kind: Literal['table', 'partitioned', 'view', 'materialized', 'foreign', 'sequence',
                  'index', 'function', 'procedure', 'type']


class DataTarget(ObjectTarget):
    page: int = Field(default=1, ge=1, le=100_000)
    limit: int = Field(default=50, ge=1, le=200)


Cell = Annotated[str, Field(max_length=65_536)]


class RowAction(ObjectTarget):
    action: Literal['insert', 'update', 'delete']
    values: dict[Identifier, Cell | None] = Field(default_factory=dict, max_length=1_600)
    key: dict[Identifier, Cell] = Field(default_factory=dict, max_length=1_600)
    version: str | None = Field(default=None, pattern=r'^[0-9]{1,10}$')


class DatabaseAction(Target):
    action: Literal['create', 'rename', 'drop']
    name: Identifier
    confirmation: Identifier | None = None


class SchemaAction(SchemaTarget):
    action: Literal['create', 'rename', 'drop']
    new_name: Identifier | None = None
    confirmation: Identifier | None = None


class RelationAction(ObjectTarget):
    action: Literal['rename', 'drop']
    new_name: Identifier | None = None
    confirmation: Identifier | None = None


class Query(Target):
    schema_name: Identifier | None = None
    statement: str = Field(min_length=1, max_length=65_536)
    mode: Literal['read', 'write', 'maintenance'] = 'read'
    limit: int = Field(default=200, ge=1, le=1_000)


def identifier(text):
    if len(text.encode('utf-8')) > 63 or '\0' in text:
        raise DomainError('Use um identificador PostgreSQL de até 63 bytes.', 422, 'pg_identifier')
    return text


def pg_error(exc):
    import psycopg

    if isinstance(exc, psycopg.errors.InsufficientPrivilege):
        status = 403
    elif isinstance(exc, psycopg.errors.QueryCanceled):
        status = 408
    elif isinstance(exc, psycopg.OperationalError) and not exc.sqlstate:
        return DomainError('A conexão PostgreSQL falhou. Confira o usuário e a senha configurados no servidor e a autenticação SCRAM.',
                           403, 'pg_connection')
    else:
        status = 400
    message = exc.diag.message_primary or 'O PostgreSQL recusou a operação.'
    return DomainError(message[:600], status, exc.sqlstate or 'pg_error')


def query_result(conn, statement, limit):
    """Protocolo estendido para uma instrução e recepção linha a linha."""
    from psycopg.errors import error_from_result
    from psycopg.generators import fetch, send
    from psycopg.pq import ExecStatus

    pgconn = conn.pgconn
    encoding = conn.info.encoding
    pgconn.send_query_params(statement.encode(encoding), None)
    pgconn.set_single_row_mode()
    conn.wait(send(pgconn))

    columns, rows, message = [], [], ''
    truncated = False
    affected = None
    budget = MAX_RESULT_BYTES
    failure = None
    while result := conn.wait(fetch(pgconn)):
        status = result.status
        if status == ExecStatus.SINGLE_TUPLE:
            if len(rows) >= limit or budget <= 0:
                truncated = True
                continue
            if not columns:
                columns = [result.fname(index).decode(encoding) for index in range(result.nfields)]
            row = []
            for index in range(result.nfields):
                value = result.get_value(0, index)
                budget -= 6
                if value is None:
                    row.append(None)
                else:
                    size = len(value)
                    row.append(value[:MAX_CELL_BYTES].decode(encoding, errors='replace')
                               + ('…' if size > MAX_CELL_BYTES else ''))
                    truncated |= size > MAX_CELL_BYTES
                    budget -= min(size, MAX_CELL_BYTES)
                if budget <= 0:
                    truncated = True
                    break
            if len(row) == result.nfields:
                rows.append(row)
        elif status in (ExecStatus.TUPLES_OK, ExecStatus.COMMAND_OK, ExecStatus.EMPTY_QUERY):
            if not columns and result.nfields:
                columns = [result.fname(index).decode(encoding) for index in range(result.nfields)]
            message = (result.command_status or b'').decode(encoding)
            affected = result.command_tuples
        elif status in (ExecStatus.COPY_IN, ExecStatus.COPY_OUT, ExecStatus.COPY_BOTH):
            conn.close()
            raise DomainError('Para exportar consultas, use o CSV da grade. COPY por fluxo exige um cliente PostgreSQL.',
                              422, 'pg_copy')
        else:
            failure = error_from_result(result, encoding=encoding)
    if failure is not None:
        raise failure
    return {'columns': columns, 'rows': rows, 'command': message, 'affected': affected,
            'truncated': truncated}


class PostgresManager:
    def __init__(self, db):
        from psycopg.conninfo import conninfo_to_dict

        parameters = conninfo_to_dict(db.settings.dsn)
        self.credentials = Credentials(username=parameters['user'], password=parameters.get('password') or '')
        user = os.getenv('ESCRITURA_POSTGRES_MANAGER_USER')
        password = os.getenv('ESCRITURA_POSTGRES_MANAGER_PASSWORD')
        configured = Credentials(username=user, password=password) if user and password else self.credentials
        self.sql_credentials = self.credentials if configured == self.credentials else configured
        self.active_database = parameters['dbname']
        self.active_schema = db.settings.schema
        self.transport = {key: parameters[key] for key in SAFE_TRANSPORT if key in parameters}
        self.prepared_logins = set()
        self.prepare_lock = Lock()

    @contextmanager
    def connect(self, database, *, console_login=None):
        import psycopg
        from psycopg.rows import dict_row

        credentials = console_login or self.credentials
        try:
            with psycopg.connect(
                **self.transport, dbname=identifier(database), user=identifier(credentials.username),
                password=credentials.password.get_secret_value(), require_auth='scram-sha-256',
                autocommit=True, row_factory=dict_row, connect_timeout=5, options='',
                application_name='escritura-postgres-manager',
            ) as conn:
                if console_login and not self.can_run_sql(conn):
                    raise DomainError('Configure um papel PostgreSQL próprio para o editor SQL no servidor.',
                                      409, 'pg_sql_role_required')
                conn.execute("SET search_path TO public")
                conn.execute("SET statement_timeout TO '20s'")
                conn.execute("SET lock_timeout TO '3s'")
                conn.execute("SET idle_in_transaction_session_timeout TO '25s'")
                yield conn
        except psycopg.Error as exc:
            raise pg_error(exc) from None

    def can_run_sql(self, conn):
        permissions = conn.execute("""
            SELECT r.rolsuper OR r.rolreplication OR r.rolbypassrls OR EXISTS (
                SELECT FROM pg_catalog.pg_roles p
                WHERE (p.rolsuper OR p.rolname = ANY(%s))
                  AND pg_catalog.pg_has_role(r.oid, p.oid, 'MEMBER')
            ) AS restricted
            FROM pg_catalog.pg_roles r WHERE r.rolname = session_user
        """, (list(UNSAFE_CONSOLE_ROLES),)).fetchone()
        return bool(permissions and not permissions['restricted'])

    @staticmethod
    def can_prepare_login(conn):
        return conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname = session_user").fetchone()['rolsuper']

    def prepare_login(self, conn, purpose):
        from psycopg import sql

        identity = '\0'.join((self.credentials.username, self.active_database, self.active_schema, purpose))
        name = 'escritura_' + purpose + '_' + sha256(identity.encode()).hexdigest()[:20]
        secret = self.credentials.password.get_secret_value()
        password = digest(secret.encode(), ('escritura-postgres-manager-v1\0' + identity).encode(), 'sha256').hex()
        if not secret:
            raise DomainError('A conexão já configurada precisa usar autenticação PostgreSQL SCRAM.',
                              409, 'pg_sql_role_required')

        marker = 'Escritura Integrated ' + purpose + ' v1'
        role = sql.Identifier(name)
        with self.prepare_lock:
            if name not in self.prepared_logins:
                with conn.transaction():
                    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (name,))
                    current = conn.execute("""
                        SELECT shobj_description(oid, 'pg_authid') AS marker
                        FROM pg_roles WHERE rolname = %s
                    """, (name,)).fetchone()
                    if current is not None and current['marker'] != marker:
                        raise DomainError('O nome reservado ao gerenciador já pertence a outro papel.',
                                          409, 'pg_console_role_conflict')
                    if current is None:
                        conn.execute(sql.SQL('CREATE ROLE {}').format(role))
                        conn.execute(sql.SQL('COMMENT ON ROLE {} IS {}').format(role, sql.Literal(marker)))
                    verifier = conn.pgconn.encrypt_password(password.encode(), name.encode(), b'scram-sha-256')
                    privileges = sql.SQL('CREATEDB' if purpose == 'restore' else 'NOCREATEDB')
                    conn.execute(sql.SQL("""
                        ALTER ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEROLE {} NOREPLICATION NOBYPASSRLS PASSWORD {}
                    """).format(role, privileges, sql.Literal(verifier.decode())))
                self.prepared_logins.add(name)
        return Credentials(username=name, password=password)

    @staticmethod
    def grant_console_schema(conn, username, schema_name, allow_create):
        from psycopg import sql

        privileges = conn.execute("""
            SELECT NOT has_schema_privilege(%(user)s, n.oid, 'USAGE') AS usage,
                   NOT has_schema_privilege(%(user)s, n.oid, 'CREATE') AS create,
                   EXISTS (
                       SELECT FROM pg_class c CROSS JOIN
                           unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) privilege
                       WHERE c.relnamespace = n.oid AND c.relkind IN ('r','p','v','m','f')
                         AND NOT has_table_privilege(%(user)s, c.oid, privilege)
                   ) AS tables,
                   EXISTS (
                       SELECT FROM pg_class c CROSS JOIN unnest(ARRAY['USAGE','SELECT','UPDATE']) privilege
                       WHERE c.relnamespace = n.oid AND c.relkind = 'S'
                         AND NOT has_sequence_privilege(%(user)s, c.oid, privilege)
                   ) AS sequences
            FROM pg_namespace n WHERE n.nspname = %(schema)s
        """, {'user': username, 'schema': schema_name}).fetchone()
        if not privileges:
            return
        schema, role = sql.Identifier(identifier(schema_name)), sql.Identifier(username)
        if privileges['usage']:
            conn.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(schema, role))
        if allow_create and privileges['create']:
            conn.execute(sql.SQL('GRANT CREATE ON SCHEMA {} TO {}').format(schema, role))
        if privileges['tables']:
            conn.execute(sql.SQL('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}').format(schema, role))
        if privileges['sequences']:
            conn.execute(sql.SQL('GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {} TO {}').format(schema, role))

    def login_for_console(self, database, schema_name=None, *, restore=False):
        from psycopg import sql

        if self.sql_credentials is not self.credentials:
            return self.sql_credentials
        with self.connect(self.active_database) as conn:
            if not self.can_prepare_login(conn):
                return self.credentials
            credentials = self.prepare_login(conn, 'restore' if restore else 'sql')
            target = sql.Identifier(identifier(database))
            role = sql.Identifier(credentials.username)
            with conn.transaction():
                conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                             (f'escritura-console-database:{database}',))
                access = conn.execute("""
                    SELECT has_database_privilege(%s, oid, 'CONNECT') AS can_connect,
                           has_database_privilege(%s, oid, 'CREATE') AS can_create
                    FROM pg_database WHERE datname = %s AND NOT datistemplate
                """, (credentials.username, credentials.username, database)).fetchone()
                if access and not access['can_connect']:
                    conn.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(target, role))
                if access and not restore and database not in {self.active_database, 'postgres'} and not access['can_create']:
                    conn.execute(sql.SQL('GRANT CREATE ON DATABASE {} TO {}').format(target, role))
        protected_schema = database == self.active_database and schema_name in {self.active_schema, 'public'}
        if not restore and schema_name and not (schema_name.startswith('pg_') or schema_name == 'information_schema'):
            with self.connect(database) as conn, conn.transaction():
                conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                             (f'escritura-console-schema:{credentials.username}:{schema_name}',))
                self.grant_console_schema(conn, credentials.username, schema_name, not protected_schema)
        return credentials

    def cluster(self):
        with self.connect(self.active_database) as conn:
            databases = conn.execute("""
                SELECT d.datname AS name, pg_get_userbyid(d.datdba) AS owner,
                       pg_encoding_to_char(d.encoding) AS encoding,
                       d.datallowconn AND has_database_privilege(d.datname, 'CONNECT') AS connect,
                       pg_has_role(d.datdba, 'USAGE') AS owned,
                       d.datistemplate AS template
                FROM pg_database d WHERE NOT d.datistemplate ORDER BY d.datname
            """).fetchall()
            role = conn.execute("""
                SELECT rolname AS name, rolcreatedb AS create_database, rolcreaterole AS create_role
                FROM pg_roles WHERE rolname = current_user
            """).fetchone()
            sql_available = (self.sql_credentials is not self.credentials
                             or self.can_run_sql(conn) or self.can_prepare_login(conn))
            return {'databases': databases, 'role': role, 'version': conn.info.parameter_status('server_version'),
                    'sql_available': sql_available}

    def database(self, conn):
        info = conn.execute("""
            SELECT current_database() AS name, pg_size_pretty(pg_database_size(current_database())) AS size,
                   current_user AS username
        """).fetchone()
        schemas = conn.execute("""
            SELECT n.nspname AS name, pg_get_userbyid(n.nspowner) AS owner,
                   has_schema_privilege(n.oid, 'USAGE') AS access,
                   n.nspname IN ('pg_catalog','information_schema') AS system
            FROM pg_namespace n
            WHERE n.nspname NOT LIKE 'pg_toast%%' AND n.nspname NOT LIKE 'pg_temp_%%'
            ORDER BY (n.nspname = 'public') DESC, n.nspname
        """).fetchall()
        return {'info': info, 'schemas': schemas}

    def objects(self, conn, schema):
        if not conn.execute("SELECT 1 FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone():
            raise DomainError('Schema não encontrado.', 404, 'pg_schema_missing')
        items = conn.execute("""
            SELECT c.oid, c.relname AS name, '' AS signature,
                   CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned'
                        WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized' WHEN 'f' THEN 'foreign'
                        WHEN 'S' THEN 'sequence' ELSE 'index' END AS kind
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f','S','i','I')
            UNION ALL
            SELECT p.oid, p.proname, pg_get_function_identity_arguments(p.oid),
                   CASE p.prokind WHEN 'p' THEN 'procedure' ELSE 'function' END
            FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname=%s AND p.prokind IN ('f','p','w')
            UNION ALL
            SELECT t.oid, t.typname, '', 'type'
            FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
            WHERE n.nspname=%s AND t.typtype IN ('d','e','r')
            ORDER BY kind, name, signature LIMIT 5001
        """, (schema, schema, schema)).fetchall()
        return {'items': items[:5000], 'truncated': len(items) > 5000}

    def relation(self, conn, target):
        item = conn.execute("""
            SELECT c.oid, c.relname AS name, c.relkind, pg_get_userbyid(c.relowner) AS owner,
                   obj_description(c.oid, 'pg_class') AS comment
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE c.oid=%s AND n.nspname=%s
        """, (target.oid, target.schema_name)).fetchone()
        kinds = {'r': 'table', 'p': 'partitioned', 'v': 'view', 'm': 'materialized',
                 'f': 'foreign', 'S': 'sequence', 'i': 'index', 'I': 'index'}
        if not item or kinds.get(item['relkind']) != target.kind:
            raise DomainError('Objeto não encontrado neste schema.', 404, 'pg_object_missing')
        return item

    def detail(self, conn, target):
        if target.kind in ('function', 'procedure'):
            row = conn.execute("""
                SELECT p.proname AS name, pg_get_userbyid(p.proowner) AS owner,
                       obj_description(p.oid,'pg_proc') AS comment, pg_get_functiondef(p.oid) AS definition
                FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                WHERE p.oid=%s AND n.nspname=%s AND p.prokind = ANY(%s)
            """, (target.oid, target.schema_name, ['p'] if target.kind == 'procedure' else ['f', 'w'])).fetchone()
        elif target.kind == 'type':
            row = conn.execute("""
                SELECT t.typname AS name, pg_get_userbyid(t.typowner) AS owner,
                       obj_description(t.oid,'pg_type') AS comment, format_type(t.typbasetype,t.typtypmod) AS base,
                       (SELECT array_agg(e.enumlabel ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid=t.oid) AS labels
                FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
                WHERE t.oid=%s AND n.nspname=%s AND t.typtype IN ('d','e','r')
            """, (target.oid, target.schema_name)).fetchone()
        else:
            row = self.relation(conn, target)
            if target.kind in ('view', 'materialized', 'index'):
                function = 'pg_get_indexdef' if target.kind == 'index' else 'pg_get_viewdef'
                row['definition'] = conn.execute(f'SELECT {function}(%s::oid) AS ddl',
                                                 (target.oid,)).fetchone()['ddl']
            if target.kind != 'index':
                row['columns'] = self.columns(conn, target.oid)
                row['constraints'] = conn.execute("""
                    SELECT conname AS name, pg_get_constraintdef(oid) AS definition
                    FROM pg_constraint WHERE conrelid=%s ORDER BY conname
                """, (target.oid,)).fetchall()
                row['primary_key'] = self.primary_key(conn, target.oid)
                row['indexes'] = conn.execute("""
                    SELECT c.relname AS name, pg_get_indexdef(i.indexrelid) AS definition, i.indisvalid AS valid
                    FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
                    WHERE i.indrelid=%s ORDER BY c.relname
                """, (target.oid,)).fetchall()
        if row is None:
            raise DomainError('Objeto não encontrado neste schema.', 404, 'pg_object_missing')
        return row

    def columns(self, conn, oid):
        return conn.execute("""
            SELECT a.attname AS name, format_type(a.atttypid,a.atttypmod) AS type,
                   NOT a.attnotnull AS nullable, pg_get_expr(d.adbin,d.adrelid) AS default,
                   a.attidentity AS identity, a.attgenerated AS generated
            FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
            WHERE a.attrelid=%s AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum
        """, (oid,)).fetchall()

    def primary_key(self, conn, oid):
        rows = conn.execute("""
            SELECT a.attname FROM pg_constraint c
            CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS cols(num,pos)
            JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=cols.num
            WHERE c.conrelid=%s AND c.contype='p' ORDER BY cols.pos
        """, (oid,)).fetchall()
        return [row['attname'] for row in rows]

    def edit_row(self, conn, target):
        from psycopg import sql

        if target.kind not in ('table', 'partitioned'):
            raise DomainError('Escolha uma tabela PostgreSQL para editar a grade.', 422, 'pg_row_kind')
        with conn.transaction():
            relation = self.relation(conn, target)
            name = sql.Identifier(target.schema_name, relation['name'])
            conn.execute(sql.SQL('LOCK TABLE {} IN ROW EXCLUSIVE MODE').format(name))
            if self.relation(conn, target)['name'] != relation['name']:
                raise DomainError('A tabela mudou. Recarregue o catálogo.', 409, 'pg_table_changed')
            columns = {column['name'] for column in self.columns(conn, target.oid)
                       if not column['generated'] and column['identity'] != 'a'}
            if not target.values.keys() <= columns:
                raise DomainError('Uma coluna informada não aceita edição.', 422, 'pg_row_column')
            if target.action == 'insert':
                if target.values:
                    fields = sql.SQL(', ').join(map(sql.Identifier, target.values))
                    placeholders = sql.SQL(', ').join(sql.Placeholder() for _ in target.values)
                    query = sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(name, fields, placeholders)
                else:
                    query = sql.SQL('INSERT INTO {} DEFAULT VALUES').format(name)
                return {'affected': conn.execute(query, list(target.values.values())).rowcount}

            key = self.primary_key(conn, target.oid)
            if not key or set(key) != target.key.keys() or not target.version:
                raise DomainError('Abra a página da tabela novamente para obter a chave e a versão do registro.',
                                  409, 'pg_row_version')
            predicates = [sql.SQL('{} = %s').format(sql.Identifier(column)) for column in key]
            conditions = sql.SQL(' AND ').join([*predicates, sql.SQL('xmin::text = %s')])
            match = [*(target.key[column] for column in key), target.version]
            if target.action == 'delete':
                count = conn.execute(sql.SQL('DELETE FROM {} WHERE {}').format(name, conditions), match).rowcount
            else:
                if not target.values or target.values.keys() & set(key):
                    raise DomainError('Informe ao menos um valor editável fora da chave primária.', 422, 'pg_row_column')
                updates = sql.SQL(', ').join(sql.SQL('{} = %s').format(sql.Identifier(column))
                                              for column in target.values)
                query = sql.SQL('UPDATE {} SET {} WHERE {}').format(name, updates, conditions)
                count = conn.execute(query, [*target.values.values(), *match]).rowcount
            if count != 1:
                raise DomainError('O registro mudou ou foi removido. Recarregue a página da tabela.',
                                  409, 'pg_row_changed')
            return {'affected': count}

    def data(self, conn, target, *, delegated=False):
        from psycopg import sql

        if target.kind not in {'table', 'partitioned', 'view', 'materialized', 'foreign', 'sequence'}:
            raise DomainError('O objeto selecionado não possui uma grade de dados.', 422, 'pg_data_kind')
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            relation = self.relation(conn, target)
            key = self.primary_key(conn, target.oid)
            versioned = bool(key) and target.kind in ('table', 'partitioned')
            order = sql.SQL('')
            if key:
                order = sql.SQL(' ORDER BY {}').format(sql.SQL(', ').join(map(sql.Identifier, key)))
            projection = sql.SQL('*, xmin::text') if versioned else sql.SQL('*')
            query = sql.SQL('SELECT {} FROM {}{}{} LIMIT {} OFFSET {}').format(
                projection, sql.SQL('ONLY ') if delegated else sql.SQL(''),
                sql.Identifier(target.schema_name, relation['name']), order,
                sql.Literal(target.limit + 1), sql.Literal((target.page - 1) * target.limit),
            )
            result = query_result(conn, query.as_string(conn), target.limit + 1)
            result['more'] = len(result['rows']) > target.limit
            result['rows'] = result['rows'][:target.limit]
            result['page'] = target.page
            result['ordered'] = bool(key)
            if versioned:
                result['columns'].pop()
                result['row_versions'] = [row.pop() for row in result['rows']]
            return result

    def server(self, conn):
        roles = conn.execute("""
            SELECT rolname AS name, rolcanlogin AS login, rolcreatedb AS create_database,
                   rolcreaterole AS create_role, rolsuper AS superuser,
                   CASE WHEN rolvaliduntil IS NULL THEN NULL ELSE rolvaliduntil::text END AS valid_until
            FROM pg_roles ORDER BY rolname LIMIT 500
        """).fetchall()
        sessions = conn.execute("""
            SELECT pid, datname AS database, usename AS username, application_name AS application,
                   backend_start, state, wait_event_type, wait_event,
                   pg_blocking_pids(pid) AS blocked_by
            FROM pg_stat_activity
            WHERE backend_type='client backend' AND pid<>pg_backend_pid()
            ORDER BY backend_start DESC LIMIT 200
        """).fetchall()
        return {'roles': roles, 'sessions': sessions}

    def database_action(self, conn, target):
        from psycopg import sql

        name = identifier(target.name)
        database = identifier(target.database)
        protected = {'template0', 'template1', self.active_database}
        if target.action == 'create':
            if name in protected:
                raise DomainError('Escolha outro nome para a nova base.', 422, 'pg_database_protected')
            conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        elif name != database and target.action == 'drop':
            raise DomainError('Informe o nome da base selecionada.', 422, 'pg_confirmation')
        elif database in protected or (target.action == 'rename' and name in protected):
            raise DomainError('A base operacional e as bases de manutenção são protegidas nesse formulário.',
                              409, 'pg_database_protected')
        elif target.action == 'drop':
            if target.confirmation != database:
                raise DomainError('Digite o nome da base para confirmar a exclusão.', 422, 'pg_confirmation')
            conn.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
        else:
            conn.execute(sql.SQL('ALTER DATABASE {} RENAME TO {}').format(sql.Identifier(database), sql.Identifier(name)))
        return {'name': name, 'action': target.action}

    def manageable_schema(self, database, name):
        ident = identifier(name)
        if (ident == 'information_schema' or ident.startswith('pg_')
                or (database == self.active_database and ident == self.active_schema)):
            raise DomainError('O schema do sistema está reservado.', 409, 'pg_protected_schema')
        return ident

    def schema_action(self, conn, target):
        from psycopg import sql

        name = self.manageable_schema(target.database, target.schema_name)
        source = sql.Identifier(name)
        if target.action == 'create':
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(source))
        elif target.action == 'rename':
            if not target.new_name:
                raise DomainError('Informe o novo nome do schema.', 422, 'pg_schema_name')
            name = self.manageable_schema(target.database, target.new_name)
            conn.execute(sql.SQL('ALTER SCHEMA {} RENAME TO {}').format(source, sql.Identifier(name)))
        else:
            if target.confirmation != name:
                raise DomainError('Digite o nome do schema para confirmar a exclusão.', 422, 'pg_confirmation')
            conn.execute(sql.SQL('DROP SCHEMA {} RESTRICT').format(source))
        return {'name': name, 'action': target.action}

    def relation_action(self, conn, target):
        from psycopg import sql

        kinds = {'table': 'TABLE', 'partitioned': 'TABLE', 'view': 'VIEW',
                 'materialized': 'MATERIALIZED VIEW', 'sequence': 'SEQUENCE'}
        kind = kinds.get(target.kind)
        if kind is None:
            raise DomainError('Selecione uma tabela, visão ou sequência.', 422, 'pg_data_kind')
        self.manageable_schema(target.database, target.schema_name)
        name = self.relation(conn, target)['name']
        source = sql.Identifier(target.schema_name, name)
        if target.action == 'rename':
            if not target.new_name:
                raise DomainError('Informe o novo nome do objeto.', 422, 'pg_object_name')
            name = identifier(target.new_name)
            conn.execute(sql.SQL('ALTER {} {} RENAME TO {}').format(sql.SQL(kind), source, sql.Identifier(name)))
        else:
            if target.confirmation != name:
                raise DomainError('Digite o nome do objeto para confirmar a exclusão.', 422, 'pg_confirmation')
            conn.execute(sql.SQL('DROP {} {} RESTRICT').format(sql.SQL(kind), source))
        return {'name': name, 'action': target.action}

    def query(self, conn, target):
        from psycopg import sql

        statement = target.statement.strip()
        if not statement or '\0' in statement:
            raise DomainError('Informe uma instrução SQL válida.', 422, 'pg_empty_query')
        if target.schema_name is not None:
            conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(identifier(target.schema_name))))
        if target.mode == 'maintenance':
            return query_result(conn, statement, target.limit)
        with conn.transaction():
            if target.mode == 'read':
                conn.execute('SET TRANSACTION READ ONLY')
            return query_result(conn, statement, target.limit)


def register(application, db):
    router = APIRouter(prefix=ROOT)
    # The PostgreSQL driver remains optional in SQLite/desktop installs.
    manager = PostgresManager(db) if db.backend == 'postgresql' and not application.state.demo else None

    def operator(request, payload=None, *, available=True, admin=False):
        user = request.state.session['user']
        with db.read() as conn:
            access = tool_access.authorize(conn, user['id'], 'postgres', admin=admin)
        if available and manager is None:
            raise DomainError('O gerenciador está disponível em instalações com PostgreSQL.', 409,
                              'pg_manager_unavailable')
        if payload is not None:
            tool_access.require_resource(access, payload.database, manager.active_database)
            if not access['admin']:
                schema = getattr(payload, 'schema_name', '')
                if (payload.database == manager.active_database or schema == 'information_schema'
                        or schema.startswith('pg_')):
                    raise DomainError('Recurso reservado à administração.', 403, 'forbidden')
        return user, access

    def record(user, operation, entity, details, outcome):
        with db.transaction() as conn:
            audit(conn, None, user['username'], outcome, 'postgres_manager', entity,
                  details | {'operation': operation})

    def mutate(user, operation, payload, execute, statement=None, credentials=None):
        credentials = credentials or manager.credentials
        details = {'database': payload.database, 'postgres_role': credentials.username}
        if isinstance(payload, DatabaseAction):
            details['name'] = payload.name
            if payload.action == 'create':
                details['database'] = payload.name
        if isinstance(payload, (RowAction, RelationAction)):
            details.update(schema=payload.schema_name, relation_oid=payload.oid)
        if isinstance(payload, (SchemaAction, RelationAction)):
            details.update(schema=payload.schema_name, name=payload.new_name)
        if statement is not None:
            details['sql_sha256'] = sha256(statement.encode()).hexdigest()
            details['schema'] = payload.schema_name
        record(user, operation, details['database'], details, 'solicitado')
        try:
            result = execute()
        except DomainError as error:
            # The original failure remains available if the DBA's command
            # disrupted access to the Escritura audit trail.
            with suppress(Exception):
                record(user, operation, details['database'], details | {'error': error.code}, 'falhou')
            raise
        with suppress(Exception):
            record(user, operation, details['database'], details, 'concluído')
        return result

    @router.get('')
    def status(request: Request):
        _, access = operator(request, available=False)
        return {'available': manager is not None, 'admin': access['admin'],
                'active_database': manager.active_database if manager else None,
               'active_schema': manager.active_schema if manager else None,
               'transfer_available': bool(manager and access['admin'] and transfer.available()),
               'transfer_limit': transfer.LIMIT}

    @router.post('/cluster')
    def cluster(request: Request):
        _, access = operator(request)
        data = manager.cluster()
        allowed = access['resources']
        with db.read() as conn:
            bindings = tool_access.resource_bindings(conn, 'postgres') if access['admin'] else {}
        data['databases'] = [item | {'company_id': bindings.get(item['name'])}
                             for item in data['databases']
                             if (access['admin'] or item['name'] != manager.active_database)
                             and (allowed is None or item['name'] in allowed)]
        data['sql_available'] &= access['admin']
        return data

    @router.post('/database')
    def database(request: Request, payload: Target):
        _, access = operator(request, payload)
        with manager.connect(payload.database) as conn:
            data = manager.database(conn)
        if not access['admin']:
            data['schemas'] = [item for item in data['schemas'] if not item['system']]
        return data

    @router.post('/objects')
    def objects(request: Request, payload: SchemaTarget):
        _, access = operator(request, payload)
        with manager.connect(payload.database) as conn:
            result = manager.objects(conn, payload.schema_name)
        if not access['admin']:
            result['items'] = [item for item in result['items'] if item['kind'] == 'table']
        return result

    @router.post('/detail')
    def detail(request: Request, payload: ObjectTarget):
        _, access = operator(request, payload)
        if not access['admin'] and payload.kind != 'table':
            raise DomainError('Objeto reservado à administração.', 403, 'forbidden')
        with manager.connect(payload.database) as conn:
            return manager.detail(conn, payload)

    @router.post('/data')
    def data(request: Request, payload: DataTarget):
        _, access = operator(request, payload)
        if not access['admin'] and payload.kind != 'table':
            raise DomainError('Objeto reservado à administração.', 403, 'forbidden')
        with manager.connect(payload.database) as conn:
            return manager.data(conn, payload, delegated=not access['admin'])

    @router.put('/company')
    def bind_company(request: Request, payload: DatabaseCompany):
        user, _ = operator(request, admin=True)
        if payload.database in {manager.active_database, 'postgres', 'template0', 'template1'}:
            raise DomainError('Selecione um banco dedicado à empresa.', 422, 'pg_shared_database')
        if not any(item['name'] == payload.database for item in manager.cluster()['databases']):
            raise DomainError('Banco não encontrado.', 404, 'pg_database_missing')
        with db.transaction() as conn:
            tool_access.assign_resource(conn, user, 'postgres', payload.database, payload.company_id)
        return {'company_id': payload.company_id}

    @router.post('/row')
    def change_row(request: Request, payload: RowAction):
        user, _ = operator(request, admin=True)

        def run():
            with manager.connect(payload.database) as conn:
                return manager.edit_row(conn, payload)

        return mutate(user, 'row_' + payload.action, payload, run)

    @router.post('/server')
    def server(request: Request):
        operator(request, admin=True)
        with manager.connect(manager.active_database) as conn:
            return manager.server(conn)

    @router.post('/database-action')
    def database_action(request: Request, payload: DatabaseAction):
        user, _ = operator(request, admin=True)

        def run():
            with manager.connect(manager.active_database) as conn:
                result = manager.database_action(conn, payload)
            with db.transaction() as conn:
                if payload.action in {'rename', 'drop'}:
                    tool_access.forget_resource(conn, 'postgres', payload.database)
                if payload.action in {'rename', 'create'}:
                    tool_access.forget_resource(conn, 'postgres', payload.name)
            return result

        return mutate(user, 'database_' + payload.action, payload, run)

    @router.post('/query')
    def query(request: Request, payload: Query):
        user, _ = operator(request, admin=True)
        login = manager.login_for_console(payload.database, payload.schema_name or 'public')

        def run():
            with manager.connect(payload.database, console_login=login) as conn:
                return manager.query(conn, payload)

        if payload.mode == 'read':
            return run()
        return mutate(user, 'sql_' + payload.mode, payload, run, payload.statement, login)

    @router.post('/schema-action')
    def schema_action(request: Request, payload: SchemaAction):
        user, _ = operator(request, payload, admin=True)

        def run():
            with manager.connect(payload.database) as conn:
                return manager.schema_action(conn, payload)

        return mutate(user, 'schema_' + payload.action, payload, run)

    @router.post('/relation-action')
    def relation_action(request: Request, payload: RelationAction):
        user, _ = operator(request, payload, admin=True)

        def run():
            with manager.connect(payload.database) as conn, conn.transaction():
                return manager.relation_action(conn, payload)

        return mutate(user, 'relation_' + payload.action, payload, run)

    @router.get('/backup')
    def backup(request: Request, database: Identifier):
        target = Target(database=identifier(database))
        user, _ = operator(request, target, admin=True)
        return mutate(user, 'database_backup', target,
                      lambda: transfer.download(manager, target.database, db.data_dir))

    @router.post('/restore')
    def restore(request: Request, database: Annotated[Identifier, Form()], file: UploadFile):
        target = Target(database=identifier(database))
        user, _ = operator(request, admin=True)
        login = manager.login_for_console(manager.active_database, restore=True)
        return mutate(user, 'database_restore', target,
                      lambda: transfer.restore(manager, target.database, file, db.data_dir, login), credentials=login)

    @router.post('/export-csv')
    def export_csv(request: Request, payload: ObjectTarget):
        user, _ = operator(request, payload, admin=True)
        return mutate(user, 'table_export_csv', payload, lambda: transfer.export_csv(manager, payload, db.data_dir))

    @router.post('/import-csv')
    def import_csv(request: Request, file: UploadFile,
                   database: Annotated[Identifier, Form()], schema_name: Annotated[Identifier, Form()],
                   oid: Annotated[int, Form(gt=0, le=4_294_967_295)], kind: Annotated[Literal['table', 'partitioned'], Form()]):
        target = ObjectTarget(database=database, schema_name=schema_name, oid=oid, kind=kind)
        user, _ = operator(request, target, admin=True)
        return mutate(user, 'table_import_csv', target, lambda: transfer.import_csv(manager, target, file))

    @router.get('/history')
    def history(request: Request):
        operator(request, admin=True)
        with db.read() as conn:
            entries = conn.execute("""
                SELECT id, actor, action, entity_id AS database, details_json, created_at
                FROM audit WHERE entity='postgres_manager' ORDER BY id DESC LIMIT 100
            """).fetchall()
        return {'items': [{key: value for key, value in row.items() if key != 'details_json'}
                          | {'details': json.loads(row['details_json'])} for row in entries]}

    application.include_router(router)
