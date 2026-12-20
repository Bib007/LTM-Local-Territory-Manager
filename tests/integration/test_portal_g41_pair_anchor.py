"""Reopen paired D20 and D21 stores from separate observer processes."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from distrikt.app.desktop_outbox import guard_path
from portal.access_policy import AccessDenied
from portal.storage import _slot_lock
from scripts.ltm2_fictional_pair_anchor import FictionalPairAnchor, _observe
import test_portal_d21_durable_sync as paired


class FictionalG41PairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_type = type("PairAnchorFixture", (paired.DurableAssignmentTests,), {})
        cls.addClassCleanup(cls.fixture_type.doClassCleanups)
        cls.fixture_type.setUpClass()

    def test_exact_paired_checkpoint_refuses_either_or_both_app_rollbacks(self):
        fixture = self.fixture_type("test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        portal = fixture.inbox.path
        guard = fixture.inbox.guard
        desktop = fixture.root
        # Snapshot genuine states before and after the current D21 transfer.
        original = {p: p.read_bytes() for p in (portal, guard)}
        temp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="d21-desktop-")))
        previous_desktop = shutil.copytree(desktop, temp / "data")
        shutil.copy2(guard_path(desktop), guard_path(previous_desktop))
        fixture.stage(fixture.digital, digital=True)
        source = fixture.witness()
        self.assertEqual(json.loads(fixture.deliver(source, fixture.exchange(source, 1, 3)))["status"], "committed")
        fixture.store.close()
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=Path("/tmp").resolve(), prefix="ltm-g41-fictional-")))
        anchor = FictionalPairAnchor(directory, desktop, portal)
        with self.assertRaises(FileNotFoundError):
            anchor.verify()
        anchor.provision()
        anchor.verify()
        local_marks = json.loads(anchor.record.read_text())
        self.assertGreater(local_marks["desktop"]["high_water"], 0)
        self.assertGreater(local_marks["portal"]["high_water"], 0)
        saved = anchor.record.read_bytes()
        mixed_d = _observe(previous_desktop, portal)
        self.assertEqual(mixed_d["desktop"]["high_water"], 0)
        self.assertEqual(mixed_d["portal"], local_marks["portal"])
        with self.assertRaises(AccessDenied):
            FictionalPairAnchor(directory, previous_desktop, portal).verify()
        with _slot_lock(portal.parent):
            for path, data in original.items():
                path.write_bytes(data)
        mixed_p = _observe(desktop, portal)
        self.assertEqual(mixed_p["portal"]["high_water"], 0)
        self.assertEqual(mixed_p["desktop"], local_marks["desktop"])
        with self.assertRaises(AccessDenied):
            anchor.verify()
        with self.assertRaises(AccessDenied):
            FictionalPairAnchor(directory, previous_desktop, portal).verify()
        with self.assertRaises(AccessDenied):
            anchor.provision()
        self.assertEqual(saved, anchor.record.read_bytes())
