"""Compatibilidade com os históricos PostgreSQL emitidos pela homologação da recepção."""
from psycopg import sql

from .postgres_backend import Migration


def historical_plan(available, data):
    return (
        available[0],
        Migration(2, 'assisted_intake', ((data / '003_assisted_intake.sql').read_text(),)),
        Migration(3, 'intake_bindings', available[4].statements),
        Migration(4, 'sync_installations', available[5].statements),
    )


def matches_prefix(checksums, plan):
    return bool(checksums) and list(checksums) == [step.checksum for step in plan[:len(checksums)]]


def align_intake_history(conn, completed, available):
    """Alinha o esquema e o diário na mesma transação protegida pela trava operacional."""
    for statement in available[1].statements:
        conn.execute(statement)
    # A primeira versão do piloto já guardava estes documentos e protocolos.
    # Ajustar as colunas e FKs preserva seus IDs, sequências e associações.
    conn.execute('ALTER TABLE rtc_receipts ALTER COLUMN issues TYPE integer')
    conn.execute('ALTER TABLE rtc_profiles ALTER COLUMN hours TYPE integer')
    for table, column in (
        ('rtc_files', 'company_id'), ('rtc_rows', 'file_id'), ('rtc_receipts', 'company_id'),
        ('rtc_profiles', 'company_id'), ('rtc_profiles', 'uid'), ('rtc_requests', 'company_id'),
        ('rtc_ibs_parts', 'company_id'),
    ):
        conn.execute(sql.SQL('ALTER TABLE {} ALTER CONSTRAINT {} DEFERRABLE INITIALLY IMMEDIATE')
                     .format(sql.Identifier(table), sql.Identifier(f'{table}_{column}_fkey')))
    for previous in range(completed, 1, -1):
        current = available[previous + 1]
        conn.execute('UPDATE _escritura_migrations SET version=%s,name=%s,checksum=%s WHERE version=%s',
                     (current.version, current.name, current.checksum, previous))
    for step in available[1:3]:
        conn.execute('INSERT INTO _escritura_migrations(version,name,checksum) VALUES(%s,%s,%s)',
                     (step.version, step.name, step.checksum))
    return completed + 2
