"""The independent anchor never grants authority or participates in runtime."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from portal import assignment_inbox as d21
from portal.access_policy import AccessDenied
from portal.storage import _slot_lock
from scripts.ltm2_fictional_portal_anchor import FictionalPortalAnchor
import test_portal_d21_durable_sync as paired


class Interrupted(BaseException):
    pass


class FictionalG41AnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_type = type("AnchorPairedFixture", (paired.DurableAssignmentTests,), {})
        cls.addClassCleanup(cls.fixture_type.doClassCleanups)
        cls.fixture_type.setUpClass()

    def setUp(self):
        # Use the exact paired V2 D21 fixture, but do not inherit its tests.
        self.fixture = self.fixture_type(
            "test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.inbox = self.fixture.inbox
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=Path("/tmp").resolve(), prefix="ltm-g41-fictional-")))
        self.anchor = FictionalPortalAnchor(self.directory, self.inbox)
        with _slot_lock(self.inbox.path.parent):
            self.anchor.provision()
        self.original = self.snapshot()

    def snapshot(self):
        return {p: p.read_bytes() for p in (self.inbox.path, self.inbox.guard)}

    def restore(self, snapshot):
        with _slot_lock(self.inbox.path.parent):
            for path, data in snapshot.items():
                path.write_bytes(data)

    def verify(self, anchor=None):
        with _slot_lock(self.inbox.path.parent):
            (anchor or self.anchor).verify()

    def commit(self, *, interrupt_before_writer=False, interrupt_before_anchor_finish=False):
        fixture = self.fixture
        fixture.stage(fixture.digital, digital=True)
        source = fixture.witness()
        message = fixture.exchange(source, 1, 3)
        real_write = d21._write_guard
        real_publish = self.inbox._publish_check
        self.prepared_commit = None
        self.receipt = None

        def write(path, value):
            if path == self.inbox.pending:
                self.prepared_commit = value["next_commit_id"]
                self.anchor.prepare(self.prepared_commit)
                if interrupt_before_writer:
                    raise Interrupted
            return real_write(path, value)

        def publish(*args, **kwargs):
            real_publish(*args, **kwargs)
            if interrupt_before_anchor_finish:
                raise Interrupted
            self.anchor.finish(self.prepared_commit)
            self.receipt = self.anchor.inspect_receipt(expected_commit=self.prepared_commit,
                expected_epoch=fixture.binding.epoch_id, request_sha256=message["payload_sha256"])

        # Installed only by this isolated test; the real guarded D21 writer,
        # socket and app commit run under the original lock, unchanged.
        with patch.object(d21, "_write_guard", side_effect=write), patch.object(
                self.inbox, "_publish_check", side_effect=publish):
            return fixture.deliver(source, message)

    def test_exact_commit_matches_and_restored_app_bytes_are_rejected(self):
        self.verify()
        with self.assertRaises(AccessDenied):
            self.anchor.verify()  # Scope cannot be acquired implicitly.
        self.assertEqual(json.loads(self.commit())["status"], "committed")
        self.verify()
        self.assertEqual(self.receipt["authority"], "verify_only")
        self.assertEqual(self.receipt["commit"], self.prepared_commit)
        self.assertEqual(self.receipt["high_water"], 1)
        with _slot_lock(self.inbox.path.parent), self.assertRaises(AccessDenied):
            self.anchor.inspect_receipt(expected_commit=str(uuid4()),
                expected_epoch=self.fixture.binding.epoch_id, request_sha256="0" * 64)
        current = self.snapshot()
        self.restore(self.original)
        with self.assertRaises(AccessDenied):
            self.verify()
        self.restore(current)
        self.verify(FictionalPortalAnchor(self.directory, self.inbox))

    def test_interruption_before_app_write_keeps_previous_state_quarantined(self):
        with self.assertRaises(Interrupted):
            self.commit(interrupt_before_writer=True)
        self.assertEqual(self.original[self.inbox.guard], self.inbox.guard.read_bytes())
        reopened = FictionalPortalAnchor(self.directory, self.inbox)
        with self.assertRaises(AccessDenied):
            self.verify(reopened)
        with _slot_lock(self.inbox.path.parent), self.assertRaises(AccessDenied):
            reopened.provision()

    def test_interrupt_after_app_commit_neither_old_nor_new_gets_implicitly_adopted(self):
        with self.assertRaises(Interrupted):
            self.commit(interrupt_before_anchor_finish=True)
        self.assertIsNone(self.receipt)
        self.assertNotEqual(self.original[self.inbox.guard], self.inbox.guard.read_bytes())
        reopened = FictionalPortalAnchor(self.directory, self.inbox)
        with self.assertRaises(AccessDenied):
            self.verify(reopened)
        with _slot_lock(self.inbox.path.parent), self.assertRaises(AccessDenied):
            self.anchor.finish(self.prepared_commit)
        self.restore(self.original)
        with self.assertRaises(AccessDenied):
            self.verify(reopened)
