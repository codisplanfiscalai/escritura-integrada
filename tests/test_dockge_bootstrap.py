"""Dockge startup and legacy backup recovery on a disposable PostgreSQL server."""
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

DSN = os.environ.get("ESCRITURA_POSTGRES_TEST_DSN")


@unittest.skipUnless(DSN, "PostgreSQL de teste requerido")
class DockgeBootstrapTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from app.postgres_backend import PostgresSettings
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.root / "data"
        self.data.mkdir()
        self.conn = self.enterContext(psycopg.connect(DSN, autocommit=True))
        self.schema = 'test_dockge_' + uuid.uuid4().hex
        self.conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.settings = PostgresSettings(DSN, schema=self.schema)
        self.addCleanup(self.drop, self.schema)
        self.enterContext(patch.dict(os.environ, ESCRITURA_DATA_DIR=str(self.data), ESCRITURA_MIGRATION_SOURCE=''))

    def drop(self, name):
        from psycopg import sql
        self.conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(name)))

    def test_restart_and_guard_unknown_or_legacy(self):
        from app.postgres_transfer import prepare_container
        from app.postgres_operational import OperationalDatabase
        from app.postgres_backend import PostgresDatabase
        legacy = self.data / 'escritura.sqlite3'
        legacy.touch()
        with self.assertRaisesRegex(ValueError, 'SQLite anterior'):
            prepare_container(self.settings, self.data)
        legacy.unlink()
        with PostgresDatabase(self.settings).transaction() as conn:
            conn.execute('CREATE TABLE manual(id int)')
        with self.assertRaisesRegex(ValueError, 'contém objetos'):
            prepare_container(self.settings, self.data)
        with PostgresDatabase(self.settings).transaction() as conn:
            conn.execute('DROP TABLE manual')
        prepare_container(self.settings, self.data)
        db = OperationalDatabase(self.settings,self.data)
        with db.transaction() as conn:
            conn.execute("INSERT INTO meta(key,value) VALUES('test-boot','preservado')")
        prepare_container(self.settings, self.data)
        with db.read() as conn:
            self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='test-boot'").fetchone()[0], 'preservado')

    def test_zip_first_start_encrypted_isolated_restore_and_corruption(self):
        from app import backup_archive, backup_crypto
        from app.business import BusinessCore
        from app.db import Database
        from app.integrations import Integrations
        from app.postgres_operational import OperationalDatabase, PostgresSettings
        from app.postgres_transfer import prepare_container, migrate_source
        source = Database(self.root / 'legado')
        BusinessCore(source,True)
        Integrations(source)
        archive = self.data / 'backup.zip'
        digest = backup_archive.build(source.path, archive)
        self.assertRaises(ValueError, migrate_source, self.settings, archive, self.data, checksum='0'*64)
        os.environ['ESCRITURA_MIGRATION_SOURCE'] = archive.name
        prepare_container(self.settings, self.data)
        prepare_container(self.settings, self.data)
        self.assertEqual(backup_archive.sha256(archive), digest)
        keys = self.root / 'keys'
        keys.mkdir(mode=0o700)
        os.environ['ESCRITURA_BACKUP_KEYRING_DIR'] = str(keys)
        backup_crypto.create_key(keys/'teste.key')
        encrypted = self.data / 'backup.eibk'
        checksum = backup_crypto.encrypt(archive,encrypted,'teste',backup_crypto.load_key('teste',self.data))
        result = migrate_source(self.settings, encrypted, self.data, isolated=True, checksum=checksum)
        self.addCleanup(self.drop,result['schema'])
        for name in (self.schema,result['schema']):
            db = OperationalDatabase(PostgresSettings(DSN,schema=name),self.data)
            with db.read() as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM companies').fetchone()[0],2)
                self.assertEqual(conn.execute('SELECT count(*) FROM _escritura_import').fetchone()[0],1)

        # Restore the previous installation's recorded backup through the panel service.
        import shutil
        from app.backups import BackupService
        service = BackupService(OperationalDatabase(self.settings,self.data))
        for legacy in (True,False):
            job = uuid.uuid4().hex
            suffix = '.zip' if legacy else '.eibk'
            shutil.copyfile(archive if legacy else encrypted,service.root/(job+suffix))
            with service.connection() as conn:
                conn.execute("INSERT INTO jobs(id,intent,config,state,created,actor,checksum) VALUES(?,?,?,'completed',0,'fixture',?)",
                             (job,job,'{}' if legacy else '{"encryption_key_id":"teste"}',digest if legacy else checksum))
            restored = service.restore_job(job)
            self.addCleanup(self.drop,restored['schema'])
            self.assertFalse(restored['activated'])
            self.assertNotEqual(restored['schema'],self.schema)


if __name__ == '__main__':
    unittest.main()
