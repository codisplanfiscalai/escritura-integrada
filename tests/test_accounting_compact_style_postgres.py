"""Real PostgreSQL acceptance for center identity and compact PDF exports."""
import unittest
from tests import test_postgres_operational as pg
import test_accounting_center_reports as centers
import test_bank_movement_report as banks

@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class CenterReportsPG(pg.PostgresFixture, centers.CenterReportTests):
    pass

@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class BankReportsPG(pg.PostgresFixture, banks.BankReportTests):
    pass
