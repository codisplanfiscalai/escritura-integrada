"""Real PostgreSQL; same synthetic HTTP scenarios and logical data fingerprints."""
import unittest
import test_postgres_operational as pg
import test_sped_native_dates_situation as tests


class Fingerprint(pg.PostgresFixture):
    def database_hash(self):
        from hashlib import sha256
        import psycopg
        from psycopg import sql
        with psycopg.connect(pg.DSN) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            names=c.execute("SELECT tablename FROM pg_tables WHERE schemaname=%s ORDER BY tablename", (self.schema,)).fetchall()
            assert names
            digest=sha256()
            for (name,) in names:
                digest.update((name+"\n").encode())
                query=sql.SQL("SELECT to_jsonb(t)::text FROM {} AS t ORDER BY 1").format(sql.Identifier(self.schema,name))
                for (row,) in c.execute(query):
                    digest.update((row+"\n").encode())
            return digest.hexdigest()


@unittest.skipUnless(pg.DSN, 'Requires PostgreSQL')
class ImportedDatesPG(Fingerprint, tests.NativeDatesSituationApiTests):
    pass


@unittest.skipUnless(pg.DSN, 'Requires PostgreSQL')
class GeneratedDatesPG(Fingerprint, tests.GeneratedDatesApiTests):
    pass
