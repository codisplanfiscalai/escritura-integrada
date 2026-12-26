"""Explicit all-or-nothing migration and bounded native PostgreSQL backups.

Imports require an empty schema. Restores create an unpredictable NEW schema;
never overwrite an existing database/schema or activate restored data.
"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

from psycopg import sql
from .postgres_backend import PostgresDatabase, PostgresSettings
from .postgres_intake_history import align_intake_history, backup_plan, intake_tables_at, matches_prefix
from .postgres_operational import DATA, MODEL, migrations, reset_sequences, tables_at
from .migration_checkpoint import copy_consistent, readonly, encode_cell, decode_cell, canonical

FORMAT='escritura-postgresql-operational-1'
MAX_BYTES=512*1024*1024
EPHEMERAL_AUTH_TABLES = frozenset({"sessions", "session_contexts", "login_attempts"})


def native_schema(conn, versions=None, *, plan=None):
    conn.execute('SELECT pg_advisory_xact_lock(1163084626,hashtext(current_schema()))')
    if conn.execute('SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() LIMIT 1').fetchone():
        raise ValueError('Destino não vazio. Nenhum dado existente será substituído.')
    conn.execute('CREATE TABLE _escritura_migrations(version integer PRIMARY KEY,name text NOT NULL,checksum text NOT NULL,applied_at timestamptz NOT NULL DEFAULT now())')
    for m in (plan if plan is not None else migrations())[:versions]:
        for statement in m.statements: conn.execute(statement)
        conn.execute('INSERT INTO _escritura_migrations(version,name,checksum) VALUES(%s,%s,%s)',(m.version,m.name,m.checksum))


def columns_sql(table, columns=None):
    return sql.SQL(',').join(map(sql.Identifier,columns or MODEL['tables'][table]['columns']))


def insert_rows(conn,table,rows,columns=None):
    columns=columns or MODEL['tables'][table]['columns']
    statement=sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(sql.Identifier(table),columns_sql(table,columns),sql.SQL(',').join(sql.Placeholder() for _ in columns))
    with conn.cursor() as cursor:
        cursor.executemany(statement,rows)


def data_digest(rows):
    """Order independent multiset digest, preserving types, duplicates and blobs."""
    total=0; count=0
    for row in rows:
        cells=[encode_cell(v) for v in row]
        total=(total+int.from_bytes(hashlib.sha256(canonical(cells)).digest(),'big')) % (1<<256)
        count+=1
    return {'count':count,'digest':f'{total:064x}'}


def pg_rows(conn,table,columns=None):
    with conn.cursor(name='transfer_rows') as cursor:
        cursor.execute(sql.SQL('SELECT {} FROM {}').format(columns_sql(table,columns),sql.Identifier(table)))
        for row in cursor: yield tuple(row.values())


def suppress_events(conn, enabled):
    # Only integration triggers owned by this application; never disable FK checks.
    for table in {o['tbl_name'] for o in MODEL['objects'] if o['type']=='trigger'}:
        conn.execute(sql.SQL('ALTER TABLE {} {} TRIGGER USER').format(sql.Identifier(table),sql.SQL('ENABLE' if enabled else 'DISABLE')))


def migrate_sqlite(settings, source, *, isolated=False):
    source=Path(source).resolve(strict=True)
    with closing(readonly(source)) as original:
        tables = {row[0] for row in original.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'companies', 'meta'} <= tables:
            raise ValueError('Origem não reconhecida como banco SQLite do Escritura.')
    schema = 'restore_' + uuid.uuid4().hex if isolated else settings.schema
    with tempfile.TemporaryDirectory(prefix='.escritura-sqlite-import-',dir=os.environ.get('ESCRITURA_DATA_DIR',source.parent)) as work:
        snapshot=Path(work)/'escritura.sqlite3'
        copy_consistent(source,snapshot)
        # Upgrade ONLY a private copy; no checkpoint, schema write or vacuum on source.
        from .db import Database
        from .integrations import Integrations
        copy=Database(work); Integrations(copy)
        with closing(readonly(snapshot)) as src:
            if src.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or src.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Origem inconsistente; importação recusada.')
            known={(o['type'],o['name']) for o in MODEL['objects']}
            known.update(('table', name) for name in MODEL['tables'])
            known.update({('index','rtc_quota'),('index','rtc_period')})
            objects={(r['type'],r['name']) for r in src.execute("SELECT type,name FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")}
            if objects-known:
                raise ValueError('Objetos SQLite adicionais exigem revisão explícita; não serão descartados.')
            actual={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if actual != set(MODEL['tables']):raise ValueError('Tabelas SQLite incompatíveis; nenhuma tabela pode ser ignorada.')
            for table,model in MODEL['tables'].items():
                names={r['name'] for r in src.execute(f'PRAGMA table_info("{table}")')}
                if names != set(model['columns']):raise ValueError('Colunas SQLite incompatíveis: '+table)
            def rows(table):
                names=','.join('"'+n+'"' for n in MODEL['tables'][table]['columns'])
                for row in src.execute(f'SELECT {names} FROM "{table}"'):
                    values=list(row)
                    if table=='integration_events':
                        index=MODEL['tables'][table]['columns'].index('resource_id'); values[index]=str(values[index])
                    yield tuple(values)
            reserves={r['name']:r['seq'] for r in src.execute('SELECT name,seq FROM sqlite_sequence')}
            for kind in ('documents','journals'):
                reserves[kind]=max(reserves.get(kind,0),src.execute('SELECT COALESCE(MAX(record_id),0) FROM bulk_deleted_movements WHERE kind=?',(kind,)).fetchone()[0])
            expected={table:data_digest(rows(table)) for table in MODEL['tables']}
            db=PostgresDatabase(settings)
            with db.transaction() as conn:
                if isolated:
                    conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
                    conn.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(sql.Identifier(schema)))
                native_schema(conn); conn.execute('SET CONSTRAINTS ALL DEFERRED'); suppress_events(conn,False)
                for table in MODEL['tables']:insert_rows(conn,table,rows(table))
                for table in MODEL['tables']:
                    if data_digest(pg_rows(conn,table))!=expected[table]:raise ValueError('Divergência após cópia: '+table)
                reset_sequences(conn,reserves); conn.execute('SET CONSTRAINTS ALL IMMEDIATE'); suppress_events(conn,True)
                conn.execute('CREATE TABLE _escritura_import(source_sha256 text NOT NULL, imported_at timestamptz NOT NULL DEFAULT now())')
                with snapshot.open('rb') as file:
                    digest=hashlib.file_digest(file,'sha256').hexdigest()
                conn.execute('INSERT INTO _escritura_import(source_sha256) VALUES(%s)',(digest,))
                if isolated:
                    for table in ('session_contexts','sessions','login_attempts'):
                        conn.execute(sql.SQL('DELETE FROM {}').format(sql.Identifier(table)))
    return {'schema':schema,'status':'imported','tables':expected,'source_preserved':True,'activated':False}


def migrate_source(settings, source, data, *, isolated=False, checksum=None):
    """Use the same validated snapshot for raw databases and application backups."""
    from . import backup_archive, backup_crypto
    source = Path(source).resolve(strict=True)
    with source.open('rb') as stream:
        header = stream.read(16)
    if header == b'SQLite format 3\x00':
        if checksum:
            raise ValueError('--sha256 é exclusivo de backups .zip e .eibk. Para SQLite ativo o snapshot inclui também o WAL.')
        return migrate_sqlite(settings, source, isolated=isolated)
    if source.suffix.lower() not in {'.zip', '.eibk'}:
        raise ValueError('Selecione escritura.sqlite3 ou um backup SQLite do Escritura (.zip ou .eibk).')
    with tempfile.TemporaryDirectory(dir=data, prefix='.escritura-backup-import-') as folder:
        target = Path(folder) / 'recuperado'
        if source.suffix.lower() == '.eibk':
            backup_crypto.restore(source, target, checksum or backup_archive.sha256(source),
                                  key_loader=lambda key: backup_crypto.load_key(key, data), work_dir=folder)
        else:
            backup_archive.restore(source, target, checksum)
        return migrate_sqlite(settings, target / 'escritura.sqlite3', isolated=isolated)


def prepare_container(settings, data):
    """Prepare only a pristine target; existing history is checked by API startup."""
    from .postgres_operational import OperationalDatabase
    data = Path(data)
    source = os.environ.get('ESCRITURA_MIGRATION_SOURCE', '').strip()
    with PostgresDatabase(settings).transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(1163084626,hashtext(current_schema()))')
        if conn.execute("SELECT to_regclass('_escritura_migrations') AS name").fetchone()['name']:
            if source and not conn.execute("SELECT to_regclass('_escritura_import') AS name").fetchone()['name']:
                raise ValueError('Destino já inicializado. Para importar uma cópia em schema novo use migrate-sqlite --new-schema.')
            return
        if conn.execute('SELECT 1 FROM pg_class WHERE relnamespace=current_schema()::regnamespace LIMIT 1').fetchone():
            raise ValueError('Schema sem histórico do Escritura contém objetos. Selecione um schema vazio ou o schema operacional correto.')
    if source:
        migrate_source(settings, data / source, data)
    elif any(os.path.lexists(data / name) for name in ('escritura.sqlite3', 'escritura.sqlite3-wal', 'escritura.sqlite3-shm')):
        raise ValueError('SQLite anterior encontrado. Pare seus escritores e indique ESCRITURA_MIGRATION_SOURCE=/data/escritura.sqlite3 para migrar.')
    else:
        OperationalDatabase(settings, data, initialize=True)


@contextmanager
def exclusive_backup_output(path):
    """Remove only the archive created by this capture, never a prior file."""
    file = path.open('xb')
    try:
        with file:
            path.chmod(0o600)
            yield file
            file.flush()
            os.fsync(file.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def capture(database,output,cancelled=lambda:False):
    output=Path(output)
    written=0
    def bounded(data):
        nonlocal written
        written+=len(data)
        if written>MAX_BYTES or cancelled():raise ValueError('Backup excede limite ou foi cancelado.')
        return data
    # Lock all app writers before establishing the repeatable read snapshot. Lock
    # outside the read transaction avoids snapshots predating a waiting writer.
    with database._connect() as raw:
        raw.execute("SELECT set_config('statement_timeout',%s,false)",(str(database.settings.statement_timeout_ms),))
        raw.execute('SELECT pg_advisory_lock(1163084626,hashtext(%s))',(database.settings.schema,))
        try:
            with PostgresDatabase(database.settings).read(snapshot=True) as conn:
                tables={};sequences={}
                imported=[]
                if conn.execute("SELECT to_regclass('_escritura_import') AS name").fetchone()['name']:
                    imported=conn.execute('SELECT source_sha256,imported_at::text FROM _escritura_import').fetchall()
                with exclusive_backup_output(output) as file:
                    # Match the SQLite archive's policy for known private key /
                    # certificate containers without silently discarding an original.
                    if conn.execute("""
                        SELECT 1 FROM stored_files
                        WHERE lower(filename) ~ '[.](pfx|p12|pem|key|env)$'
                          OR position(convert_to('PRIVATE KEY-----','UTF8') IN content)>0
                          OR position(convert_to('CERTIFICATE-----','UTF8') IN content)>0
                        LIMIT 1
                    """).fetchone():
                        raise ValueError('Original contém certificado ou segredo; revisão local necessária.')
                    with ZipFile(file,'w',ZIP_DEFLATED) as archive:
                        for table,model in tables_at(migrations()[-1].version).items():
                            bounded(b'')
                            with archive.open(table+'.jsonl','w') as dst:
                                def rows():
                                    # Preserve the full archive inventory and empty
                                    # multiset digest for backward-compatible restore.
                                    if table in EPHEMERAL_AUTH_TABLES:
                                        return
                                    for row in pg_rows(conn,table,model["columns"]):
                                        dst.write(bounded(canonical([encode_cell(v) for v in row])+b'\n'))
                                        yield row
                                tables[table]=data_digest(rows())
                            if model['identity']:
                                seq=conn.execute('SELECT pg_get_serial_sequence(%s,%s) AS name',(table,model['identity'])).fetchone()['name']
                                parts=[p.strip('"') for p in seq.split('.')]
                                r=conn.execute(sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier(*parts))).fetchone()
                                sequences[table]=int(r['last_value']) if r['is_called'] else int(r['last_value'])-1
                        assistant = None
                        # Historical database-only exports have no application
                        # directory; keep their native backup path available.
                        data_dir = getattr(database, 'data_dir', None)
                        if data_dir is not None and (Path(data_dir)/'assistant'/'assistant.sqlite').exists():
                            from ._assistant_vendor.argws_assistant.recovery import capture as capture_assistant
                            with tempfile.TemporaryDirectory(prefix='assistant-pg-backup-', dir=output.parent) as folder:
                                private = Path(folder)/'assistant-state.zip'
                                assistant = capture_assistant(Path(data_dir)/'assistant', private)
                                if written+private.stat().st_size>MAX_BYTES: raise ValueError('Backup excede limite.')
                                archive.write(private,'assistant-state.zip')
                        manifest={'format':FORMAT,'tables':tables,'sequences':sequences,'migration_checksums':[m.checksum for m in migrations()],'sqlite_import':imported,'assistant':assistant}
                        archive.writestr('manifest.json',bounded(canonical(manifest)))
                return manifest
        finally:
            raw.execute('SELECT pg_advisory_unlock(1163084626,hashtext(%s))',(database.settings.schema,))


def restore_new(database,archive_path, *, verify_only=False):
    schema='restore_'+uuid.uuid4().hex
    with ZipFile(archive_path) as archive:
        infos=archive.infolist()
        names={i.filename for i in infos}
        if 'manifest.json' not in names or len(infos)!=len(names) or sum(i.file_size for i in infos)>MAX_BYTES:
            raise ValueError('Conteúdo/tamanho de backup inválido.')
        manifest=json.loads(archive.read('manifest.json'))
        history=manifest.get('migration_checksums',[])
        if manifest.get('format') != FORMAT or not isinstance(history, list) or not history:
            raise ValueError('Backup/schema incompatível.')
        available = migrations()
        plan = available
        legacy = not matches_prefix(history, available)
        if legacy:
            plan = backup_plan(history, available, DATA)
            if plan is None:
                raise ValueError('Backup/schema incompatível.')
        version = len(history)
        tables = intake_tables_at(version, plan, tables_at) if legacy else tables_at(version)
        additional = {'assistant-state.zip'} if manifest.get('assistant') else set()
        if names!={t+'.jsonl' for t in tables}|{'manifest.json'}|additional or set(manifest.get('tables',{}))!=set(tables):
            raise ValueError('Conjunto de tabelas do backup incompatível.')
        assistant_target = None
        if manifest.get('assistant'):
            from ._assistant_vendor.argws_assistant.recovery import restore as restore_assistant
            with tempfile.TemporaryDirectory(prefix='assistant-pg-restore-', dir=database.data_dir) as folder:
                import shutil
                private=Path(folder)/'assistant-state.zip'
                with archive.open('assistant-state.zip') as src, private.open('xb') as dst:
                    private.chmod(0o600);shutil.copyfileobj(src,dst)
                restored=Path(folder)/'validated'
                restore_assistant(private,restored,'escriture',manifest['assistant']['sha256'])
                if not verify_only:
                    assistant_target=database.data_dir/('assistant-'+schema)
                    restored.rename(assistant_target)
        # CREATE SCHEMA and all contents commit atomically. Random destination is
        # never accepted from an HTTP payload; a collision fails without overwrite.
        with PostgresDatabase(database.settings).transaction() as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            conn.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(sql.Identifier(schema)))
            native_schema(conn,len(history),plan=plan);conn.execute('SET CONSTRAINTS ALL DEFERRED');suppress_events(conn,False)
            for table in tables:
                def rows():
                    with archive.open(table+'.jsonl') as stream:
                        for line in stream:
                            values=[decode_cell(v) for v in json.loads(line)]
                            if len(values)!=len(tables[table]['columns']):raise ValueError('Colunas divergentes')
                            yield values
                insert_rows(conn,table,rows(),tables[table]['columns'])
                if data_digest(pg_rows(conn,table,tables[table]['columns']))!=manifest['tables'][table]:raise ValueError('Restauração divergente: '+table)
            conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
            if legacy or version < len(available):
                reset_sequences(conn,manifest['sequences'],tables=tables)
            suppress_events(conn,True)
            imported=manifest.get('sqlite_import',[])
            if imported:
                if len(imported)!=1 or not isinstance(imported[0].get('source_sha256'),str) or len(imported[0]['source_sha256'])!=64:
                    raise ValueError('Marcador de migração inválido.')
                conn.execute('CREATE TABLE _escritura_import(source_sha256 text NOT NULL,imported_at timestamptz NOT NULL DEFAULT now())')
                conn.execute('INSERT INTO _escritura_import VALUES(%s,%s)',(imported[0]['source_sha256'],imported[0]['imported_at']))
            if legacy:
                version = align_intake_history(conn, version, available, plan)
            for m in available[version:]:
                for statement in m.statements: conn.execute(statement)
                conn.execute('INSERT INTO _escritura_migrations(version,name,checksum) VALUES(%s,%s,%s)',(m.version,m.name,m.checksum))
            reset_sequences(conn,manifest['sequences'])
            # Authentication sessions are invalidated only after exact reconciliation.
            for table in ('session_contexts','sessions','login_attempts'):
                conn.execute(sql.SQL('DELETE FROM {}').format(sql.Identifier(table)))
            if verify_only:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    return {'backend':'postgresql','schema':None if verify_only else schema,'status':'verified' if verify_only else 'restored','activated':False,
            **({'assistant_state_directory':str(assistant_target)} if assistant_target else {})}


def main():
    import argparse
    from .postgres_operational import OperationalDatabase,settings_from_env
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('initialize','migrate-sqlite','backup','restore'))
    parser.add_argument('--source',type=Path);parser.add_argument('--output',type=Path)
    parser.add_argument('--acknowledge-stopped-sqlite',action='store_true')
    parser.add_argument('--new-schema',action='store_true',help='Migrar uma cópia para schema novo e isolado.')
    parser.add_argument('--sha256',help='Checksum externo do pacote ZIP ou EIBK.')
    args=parser.parse_args();settings=settings_from_env();data=os.environ.get('ESCRITURA_DATA_DIR','/data')
    if args.action=='initialize':
        if (Path(data)/'escritura.sqlite3').exists():raise ValueError('SQLite existente: use migrate-sqlite explicitamente.')
        OperationalDatabase(settings,data,initialize=True);result={'status':'initialized'}
    elif args.action=='migrate-sqlite':
        if not args.acknowledge_stopped_sqlite or not args.source:raise ValueError('Pare os escritores SQLite e confirme --acknowledge-stopped-sqlite e --source.')
        result=migrate_source(settings,args.source,data,isolated=args.new_schema,checksum=args.sha256)
    else:
        db=OperationalDatabase(settings,data)
        if args.action=='backup':
            if not args.output:raise ValueError('--output obrigatório')
            result=capture(db,args.output)
        else:
            if not args.source:raise ValueError('--source obrigatório')
            result=restore_new(db,args.source)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
