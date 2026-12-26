"""The combined release smoke and ADN pause regressions on real PostgreSQL."""
import unittest
import test_postgres_operational as pg
import test_reception_adn_regressions as adn
import test_release_composition_fiscal as smoke


@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class PostgresReleaseComposition(pg.PostgresFixture, smoke.ReleaseFiscalCompositionTests):
    snapshot = pg.PostgresSalesTests.snapshot

    def setUp(self):
        super().setUp()
        self.assertEqual('postgresql', self.core.db.backend)


@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class PostgresAdnPause(pg.PostgresFixture, adn.AdnTimingRegressionTests):
    def setUp(self):
        super().setUp()
        self.assertEqual('postgresql', self.core.db.backend)
