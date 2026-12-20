"""Independent rollback evidence for the existing D20/D24 fixture writer."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop_outbox import OutboxQuarantined, _Ticket
from profile_accounts import ProfileAccounts
from scripts.ltm2_fictional_desktop_anchor import FictionalDesktopAnchor


class Interrupted(BaseException):
    pass


class FictionalDesktopAnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_portal_d21_durable_sync import DurableAssignmentTests

        cls.fixture_type = type("DesktopAnchorPairedFixture", (DurableAssignmentTests,), {})
        cls.addClassCleanup(cls.fixture_type.doClassCleanups)
        cls.fixture_type.setUpClass()

    def setUp(self):
        fixture = self.fixture = self.fixture_type(
            "test_d24_return_ack_surrender_release_and_new_generation")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.accounts = ProfileAccounts(fixture.root)
        self.accounts.bootstrap("Fiktiv G41-administrator", "Fictional test password 20!")
        self.token = self.accounts.login("Fiktiv G41-administrator", "Fictional test password 20!", "TEST-G41")
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=Path("/tmp").resolve(), prefix="ltm-g41-fictional-desktop-")))
        self.anchor = self.reopen_anchor()
        self.provision(self.anchor)
        self.original = self.snapshot()

    def reopen_anchor(self):
        return FictionalDesktopAnchor(self.directory, self.fixture.store, self.accounts, self.token)

    @staticmethod
    def provision(anchor):
        with anchor.authorized():
            anchor.provision()

    @staticmethod
    def verify(anchor):
        with anchor.authorized():
            anchor.verify()

    def snapshot(self):
        fixture = self.fixture
        guard = fixture.store._desktop_outbox.path
        fixture.store.close()
        contents = {p: p.read_bytes() for p in (guard, *fixture.root.glob("*.sqlite3"))}
        fixture.d24_r1_reopen()
        self.anchor = self.reopen_anchor()
        return contents

    def restore(self, snapshot):
        fixture = self.fixture
        fixture.store.close()
        for path, data in snapshot.items():
            path.write_bytes(data)
        fixture.d24_r1_reopen()
        return self.reopen_anchor()

    def commit(self, *, interrupt_before_sql=False, interrupt_before_finish=False):
        anchor = self.anchor
        begin, after_commit = _Ticket._begin, _Ticket.after_commit

        def begin_with_anchor(ticket):
            anchor.prepare(ticket)
            if interrupt_before_sql:
                raise Interrupted
            return begin(ticket)

        def finish_with_anchor(ticket):
            after_commit(ticket)
            if interrupt_before_finish:
                self.interrupted_ticket = ticket
                raise Interrupted
            anchor.finish(ticket)

        # Only the test installs observation hooks. The real Store transaction,
        # D20 writer flock, SQLite commit and guard publication are unchanged.
        with anchor.authorized(), patch.object(_Ticket, "_begin", begin_with_anchor), patch.object(
                _Ticket, "after_commit", finish_with_anchor):
            self.fixture.stage(self.fixture.digital, digital=True)

    def test_exact_writer_finishes_and_older_database_and_sidecar_do_not_open(self):
        with self.assertRaises(OutboxQuarantined):
            self.anchor.verify()
        role = self.accounts.save_role(self.token, "Fiktiv læser", ["ib.view"])
        password = "Fictional reader password 20!"
        self.accounts.save_user(self.token, "Fiktiv læser", [role], password=password)
        reader = self.accounts.login("Fiktiv læser", password, "TEST-G41-reader")
        limited = FictionalDesktopAnchor(self.directory, self.fixture.store, self.accounts, reader)
        with self.assertRaises(OutboxQuarantined):
            self.verify(limited)

        self.commit()
        self.verify(self.anchor)
        current = self.snapshot()
        older = self.restore(self.original)
        # D20 by itself opens the internally consistent earlier DB+guard.
        self.assertEqual(self.fixture.store._desktop_outbox.verify()["guard_revision"], 1)
        with self.assertRaises(OutboxQuarantined):
            self.verify(older)
        self.verify(self.restore(current))

    def test_interruption_before_sql_leaves_original_database_quarantined(self):
        with self.assertRaises(Interrupted):
            self.commit(interrupt_before_sql=True)
        self.assertEqual(self.snapshot(), self.original)
        with self.assertRaises(OutboxQuarantined):
            self.verify(self.anchor)
        with self.assertRaises(OutboxQuarantined):
            self.provision(self.anchor)

    def test_interruption_after_sql_cannot_finish_in_a_new_hold(self):
        with self.assertRaises(Interrupted):
            self.commit(interrupt_before_finish=True)
        self.assertEqual(self.fixture.store._desktop_outbox.verify()["guard_revision"], 2)
        with self.assertRaises(OutboxQuarantined), self.anchor.authorized():
            self.anchor.finish(self.interrupted_ticket)

        def try_finishing_old_ticket(new_ticket):
            self.assertIsNot(new_ticket, self.interrupted_ticket)
            self.assertIs(self.fixture.store._desktop_outbox.active, new_ticket)
            self.anchor.finish(self.interrupted_ticket)

        with self.assertRaises(OutboxQuarantined), self.anchor.authorized(), patch.object(
                _Ticket, "_begin", try_finishing_old_ticket):
            self.fixture.stage(self.fixture.physical)
        current = self.snapshot()
        with self.assertRaises(OutboxQuarantined):
            self.verify(self.anchor)
        with self.assertRaises(OutboxQuarantined):
            self.verify(self.restore(self.original))
        with self.assertRaises(OutboxQuarantined):
            self.verify(self.restore(current))
