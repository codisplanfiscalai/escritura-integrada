"""Durable download work. The parent table keeps its name throughout the SQLite rebuild."""
from pathlib import Path

DDL = (Path(__file__).parent / "data" / "nfce_downloads.sql").read_text()
TABLE_COLUMNS = {
    "monitor_runtime": "credential report seen",
    "nfce_download_batches": "id company_id establishment period requested_installation_id requested_by idempotency_key request_hash selection control version created_at updated_at completed_at",
    "nfce_download_tasks": "id company_id establishment provider environment access_key period installation state generation attempts_cycle next_at expires worker lease_hash error sha protocol archive_id created_at updated_at",
    "nfce_download_batch_items": "company_id establishment batch_id task_id position result effective_installation_id origin sha protocol archive_id reason completed_at",
    "nfce_download_attempts": "company_id establishment task_id generation credential worker lease_hash expires started_at finished_at outcome error sha protocol",
    "nfce_download_exports": "id company_id establishment batch_id manifest parts created_at expires",
}


def migrate(conn):
    from .intake import DDL as intake
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        columns = [r[1] for r in conn.execute("PRAGMA table_info(intake_batches)")]
        if "channel" not in columns:
            related = list(conn.execute("""SELECT sql FROM sqlite_master WHERE tbl_name='intake_batches'
                AND type IN ('index','trigger') AND sql IS NOT NULL"""))
            create = intake.split(";", 1)[0].replace("IF NOT EXISTS intake_batches", "nfce_intake_upgrade", 1)
            conn.execute(create)
            fields = ",".join(columns)
            conn.execute(f"INSERT INTO nfce_intake_upgrade({fields}) SELECT {fields} FROM intake_batches")
            conn.execute("DROP TABLE intake_batches")
            conn.execute("ALTER TABLE nfce_intake_upgrade RENAME TO intake_batches")
            for row in related:
                conn.execute(row[0])
            if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Falha de integridade ao atualizar os canais de recepção.")
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
