"""Fixed fictional aggregates; no arbitrary queries or real disclosure adapter."""
from datetime import datetime, timedelta, timezone
import unittest

from portal.access_policy import AccessDenied, AccessPolicy, Session
from portal.config import PortalConfig
from portal.fixture_login import local_fixture_login
from portal.fixture_statistics import compose_statistics_fixture
from portal.fixtures import fixture_id


class FixtureAggregateTests(unittest.TestCase):
    def test_same_minimized_release_for_publisher_and_group_assistant(self):
        started = datetime.now(timezone.utc)
        results = []
        for group_role in (False, True):
            with local_fixture_login(PortalConfig(mode="test", port=18790),
                                     with_proposals=group_role) as auth:
                transport = auth.transport
                db = transport._db
                authority = transport._b11._authority
                descriptor = transport.descriptor()
                sender = descriptor["installation_id"]
                epoch = descriptor["security_epoch_id"]
                route = compose_statistics_fixture(db, authority, installation=sender, epoch=epoch,
                                                   started=started, valid_until=started + timedelta(minutes=5)
                                                   )["statistics.congregation"]
                self.assertTrue(route.validate(b"{}"))
                for bad in (b'{"filters":{}}', b'{"group_id":"test"}', b'{"period":"service"}', b'{ }'):
                    self.assertFalse(route.validate(bad))
                session = Session(auth.account_id, fixture_id("publisher", 1), sender, epoch, 1, "authenticated")
                policy = AccessPolicy(db, authority)
                self.assertIsNone(authority.statistics())
                db.execute("BEGIN")
                try:
                    output = policy.congregation_statistics(session)
                    self.assertEqual(set(output), {"statistics_revision", "as_of", "periods", "territory_totals"})
                    self.assertEqual(set(output["periods"]), {"calendar", "service", "rolling"})
                    self.assertEqual(output["periods"]["service"]["completed_territories"], 90)
                    self.assertNotIn("TEST-PUBLISHER", repr(output))
                    self.assertFalse(authority.disclosure_safe(output | {"group": "test"}))
                    with self.assertRaises(AccessDenied):
                        policy.congregation_statistics(session, filters={})
                    results.append(output)
                finally:
                    db.execute("ROLLBACK")
        self.assertEqual(*results)
