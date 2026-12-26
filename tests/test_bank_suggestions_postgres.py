"""Selected reconciliation trajectories with the operational PostgreSQL backend."""
import unittest
from tests import test_postgres_operational as pg
import test_business as business


class ApiFixture:
    setUp = business.BusinessTests.setUp
    tearDown = business.BusinessTests.tearDown
    scope = business.BusinessTests.scope
    activate = business.BusinessTests.activate
    create_company = business.BusinessTests.create_company
    title = business.BusinessTests.title
    post = business.BusinessTests.post
    bank = business.BusinessTests.bank

@unittest.skipUnless(pg.DSN,'Requires disposable PostgreSQL 17')
class BankFlows(pg.PostgresFixture,ApiFixture,unittest.TestCase):
    test_suggestions = business.BusinessTests.test_bank_suggestions_distinguish_individual_and_partial_allocation
    test_reversible = business.BusinessTests.test_group_allocation_is_explicit_and_reversible
    test_atomic = business.BusinessTests.test_allocation_excess_rolls_back_earlier_settlement
