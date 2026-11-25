"""Native database dumps and transactional restoration to newly created databases."""
from pathlib import Path
import shutil
import tempfile

from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .core import DomainError
from .postgres_backup_probe import MAX_LOG, ProbeError, run

LIMIT = 1024 * 1024 * 1024
CSV_LIMIT = 128 * 1024 * 1024
TOOL_DIR = Path('/opt/escritura/postgres/bin')


def tool(name):
    installed = TOOL_DIR / name
    return str(installed) if installed.is_file() else shutil.which(name)


def available():
    return bool(tool('pg_dump') and tool('pg_restore'))


def tool_env(manager, database, credentials):
    env = {f'PG{key.upper()}': value for key, value in manager.transport.items()}
    env.update(PGDATABASE=database, PGUSER=credentials.username,
               PGPASSWORD=credentials.password.get_secret_value(), PGREQUIREAUTH='scram-sha-256',
               PGCONNECT_TIMEOUT='5', PGAPPNAME='escritura-postgres-transfer',
               PGOPTIONS='-c lock_timeout=5000', LANG='C')
    if TOOL_DIR.is_dir():
        env['LD_LIBRARY_PATH'] = str(TOOL_DIR.parent / 'lib')
    return env


def command(name, args, env, out, *, limit=MAX_LOG):
    path = tool(name)
    if not path:
        raise DomainError('Os utilitários PostgreSQL desta instalação estão indisponíveis.', 409, 'pg_tools')
    try:
        run([path, *args], env=env, output=out, timeout=300, limit=limit)
    except ProbeError as error:
        if error.code in {'output_limit', 'disk_space'}:
            raise DomainError('A transferência excedeu o limite de tamanho ou o espaço livre.', 413, 'pg_transfer_limit') from None
        if error.code == 'timeout':
            raise DomainError('A operação PostgreSQL excedeu cinco minutos.', 408, 'pg_transfer_timeout') from None
        raise DomainError('O utilitário PostgreSQL recusou a operação. Confira o formato, a versão e as permissões.',
                          422, 'pg_transfer_failed') from None


def download(manager, database, data_dir):
    area = tempfile.TemporaryDirectory(prefix='.pg-export-', dir=data_dir)
    try:
        output = Path(area.name) / 'database.dump'
        env = tool_env(manager, database, manager.credentials)
        command('pg_dump', ['--format=custom', '--no-owner', '--no-acl', '--no-password',
                            '--lock-wait-timeout=5000'], env, output, limit=LIMIT)
        return FileResponse(output, filename=database + '.dump', media_type='application/octet-stream',
                            background=BackgroundTask(area.cleanup))
    except BaseException:
        area.cleanup()
        raise


def restore(manager, database, upload, data_dir):
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    if database in {manager.active_database, 'postgres', 'template0', 'template1'}:
        raise DomainError('Escolha outro nome para o novo banco.', 409, 'pg_restore_target')
    if upload.size is not None and upload.size > LIMIT:
        raise DomainError('O backup deve ter até 1 GiB.', 413, 'pg_transfer_limit')
    env = tool_env(manager, database, manager.sql_credentials)
    with tempfile.TemporaryDirectory(prefix='.pg-import-', dir=data_dir) as directory:
        area = Path(directory)
        path = area / 'database.dump'
        if upload.file.read(5) != b'PGDMP':
            raise DomainError('Selecione um arquivo PostgreSQL no formato custom (.dump).', 422, 'pg_archive')
        total = 5
        with path.open('xb') as output:
            output.write(b'PGDMP')
            while block := upload.file.read(1024 * 1024):
                total += len(block)
                if total > LIMIT:
                    raise DomainError('O backup deve ter até 1 GiB.', 413, 'pg_transfer_limit')
                output.write(block)

        command('pg_restore', ['--list', str(path)], env, area / 'catalog')
        with manager.connect(manager.active_database, sql_console=True) as conn:
            role = conn.execute("""
                SELECT rolcreatedb AND NOT rolcreaterole AND NOT rolbypassrls
                    AND NOT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) AS allowed
                FROM pg_roles r WHERE rolname=session_user
            """).fetchone()
            if not role or not role['allowed']:
                raise DomainError('A restauração exige um papel dedicado com CREATEDB e sem vínculos com outros papéis.',
                                  409, 'pg_restore_role')
            if conn.execute('SELECT 1 FROM pg_database WHERE datname=%s', (database,)).fetchone():
                raise DomainError('O banco de destino já existe. Escolha um nome livre.', 409, 'pg_restore_target')
            conn.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(database)))
        try:
            command('pg_restore', ['--no-password', '--single-transaction', '--exit-on-error', '--no-owner',
                                   '--no-acl', '--no-tablespaces', '--no-security-labels',
                                   '--dbname=' + make_conninfo(dbname=database),
                                   str(path)], env, area / 'restore')
        except DomainError as error:
            raise DomainError(f'A restauração falhou. O banco separado “{database}” pode ter ficado vazio e pode ser conferido pelo catálogo.',
                              error.status, error.code) from None
    return {'name': database}


def csv_statement(conn, manager, target, importing):
    from psycopg import sql

    if target.kind not in {'table', 'partitioned'}:
        raise DomainError('Selecione uma tabela PostgreSQL.', 422, 'pg_data_kind')
    relation = manager.relation(conn, target)
    columns = [sql.Identifier(col['name']) for col in manager.columns(conn, target.oid) if not col['generated']]
    if not columns:
        raise DomainError('A tabela não contém colunas transferíveis.', 422, 'pg_data_kind')
    table = sql.Identifier(target.schema_name, relation['name'])
    names = sql.SQL(', ').join(columns)
    if importing:
        return sql.SQL("COPY {} ({}) FROM STDIN (FORMAT CSV, HEADER MATCH, ENCODING 'UTF8')").format(table, names)
    return sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT (FORMAT CSV, HEADER, ENCODING 'UTF8')").format(names, table)


def export_csv(manager, target, data_dir):
    area = tempfile.TemporaryDirectory(prefix='.csv-export-', dir=data_dir)
    try:
        path = Path(area.name) / 'table.csv'
        total = 0
        with manager.connect(target.database) as conn, conn.transaction(), path.open('xb') as output:
            conn.execute('SET TRANSACTION READ ONLY')
            statement = csv_statement(conn, manager, target, False)
            with conn.cursor().copy(statement) as copy:
                while block := copy.read():
                    total += len(block)
                    if total > CSV_LIMIT:
                        raise DomainError('O CSV excedeu o limite de 128 MiB.', 413, 'pg_csv_limit')
                    output.write(block)
        return FileResponse(path, filename='tabela.csv', media_type='text/csv',
                            background=BackgroundTask(area.cleanup))
    except BaseException:
        area.cleanup()
        raise


def import_csv(manager, target, upload):
    if upload.size is not None and upload.size > CSV_LIMIT:
        raise DomainError('O CSV deve ter até 128 MiB.', 413, 'pg_csv_limit')
    first = upload.file.read(3)
    if first != b'\xef\xbb\xbf':
        upload.file.seek(0)
    with manager.connect(target.database) as conn, conn.transaction(), conn.cursor() as cursor:
        statement = csv_statement(conn, manager, target, True)
        total = 0
        with cursor.copy(statement) as copy:
            while block := upload.file.read(128 * 1024):
                total += len(block)
                if total > CSV_LIMIT:
                    raise DomainError('O CSV deve ter até 128 MiB.', 413, 'pg_csv_limit')
                copy.write(block)
        return {'rows': cursor.rowcount}
