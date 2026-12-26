"""The existing Desktop beta slug can own a fresh fictional 2.0 workspace."""
import os
from pathlib import Path
import tempfile
import unittest

from server import acquire_lock
from store import Store
from scripts.haos_beta10_upgrade.upgrade_entry import FRESH_PROFILE, _fresh_workspace


class FreshDesktopProfileTests(unittest.TestCase):
    def setUp(self):
        self.volume = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.fresh = self.volume / FRESH_PROFILE
        self.fresh.mkdir(mode=0o700)
        self.legacy = self.volume / "distrikt-beta"
        self.legacy.mkdir()
        self.stable = self.volume / "distrikt"
        self.stable.mkdir()
        (self.legacy / "canary").write_bytes(b"fictional legacy")
        (self.stable / "canary").write_bytes(b"fictional stable")
        original_umask = os.umask(0o077)
        self.addCleanup(os.umask, original_umask)

    def test_workspace_reopens_with_its_data_without_reading_legacy_or_stable(self):
        with _fresh_workspace(self.volume, Store, acquire_lock) as store:
            self.assertEqual(len(store.state()["cards"]), 3)
            store.mutate("card.save", {"number": "TEST-KEPT", "name": "Fiktivt kort",
                                       "kind": "By", "temporary": True})
        with _fresh_workspace(self.volume, Store, acquire_lock) as store:
            self.assertEqual({card["number"] for card in store.state()["cards"]},
                             {"TEST-1", "TEST-2", "TEST-3", "TEST-KEPT"})
        self.assertEqual((self.legacy / "canary").read_bytes(), b"fictional legacy")
        self.assertEqual((self.stable / "canary").read_bytes(), b"fictional stable")

    def test_workspace_does_not_adopt_unmarked_data(self):
        (self.fresh / "workspace").mkdir()
        (self.fresh / "workspace" / "canary").touch()
        with self.assertRaises((ValueError, FileNotFoundError)):
            with _fresh_workspace(self.volume, Store, acquire_lock):
                self.fail("An unrelated workspace was opened")
        self.assertTrue((self.fresh / "workspace" / "canary").exists())
