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


class NormalEmptyDesktopProfileTests(unittest.TestCase):
    def setUp(self):
        self.volume = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(os.umask, os.umask(0o077))

    def test_normal_volume_starts_without_seeding_and_keeps_new_paper_records(self):
        from scripts.haos_beta10_upgrade.upgrade_entry import normal_empty_profile

        (self.volume / "options.json").write_text("{}")
        self.assertTrue(normal_empty_profile(self.volume))
        (self.volume / FRESH_PROFILE).mkdir(mode=0o700)
        with _fresh_workspace(self.volume, Store, acquire_lock, normal_empty=True) as store:
            state = store.state()
            self.assertEqual((state["cards"], state["publishers"]), ([], []))
            self.assertIsNot(state["settings"].get("portal_opt_in"), True)
            store.mutate("card.save", {"number": "F31-01", "name": "Fiktivt papirkort",
                                       "kind": "By", "temporary": True})
        (self.volume / "ltm-deployment").mkdir()
        self.assertTrue(normal_empty_profile(self.volume))
        with _fresh_workspace(self.volume, Store, acquire_lock, normal_empty=True) as store:
            self.assertEqual([card["number"] for card in store.state()["cards"]], ["F31-01"])

    def test_unknown_or_earlier_volume_is_not_an_empty_install(self):
        from scripts.haos_beta10_upgrade.upgrade_entry import normal_empty_profile

        (self.volume / "distrikt-beta").mkdir()
        (self.volume / "distrikt-beta" / "canary").write_bytes(b"untouched")
        self.assertFalse(normal_empty_profile(self.volume))
        self.assertEqual((self.volume / "distrikt-beta" / "canary").read_bytes(), b"untouched")

    def test_existing_seeded_fixture_is_not_adopted_as_a_normal_empty_profile(self):
        (self.volume / FRESH_PROFILE).mkdir(mode=0o700)
        with _fresh_workspace(self.volume, Store, acquire_lock) as store:
            self.assertEqual(len(store.state()["cards"]), 3)
        with self.assertRaisesRegex(ValueError, "Unknown fictional profile format"):
            with _fresh_workspace(self.volume, Store, acquire_lock, normal_empty=True):
                self.fail("The seeded test profile was silently adopted")

    def test_requires_an_explicit_password(self):
        from scripts.haos_beta10_upgrade.upgrade_entry import normal_empty_password

        for value in (None, "", "short", True, "X"*1025):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(ValueError):
                    normal_empty_password({"password": value})
        self.assertEqual(normal_empty_password({"password": "Fake-Desktop-Pass"}), "Fake-Desktop-Pass")
