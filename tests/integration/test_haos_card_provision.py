"""Normal app-owned empty slots, no fixture adoption or overwrite."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from portal import haos_pair_setup
from portal.access_policy import AccessDenied
from portal.haos_card_provision import prepare_empty_card_journal
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.peer_pairing import Binding
from portal.storage import DB_NAME


class EmptyNormalCardJournalTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.binding = Binding(*(str(uuid4()) for _ in range(3)), "a" * 64, "b" * 64, "2.0.0")
        self.opts = dict(binding=self.binding, desktop_stream=str(uuid4()), portal_stream=str(uuid4()),
                         receipt_key=b"x" * 32)
        self.roots = {}
        for role in ("desktop", "portal"):
            root = self.home / role
            root.mkdir(mode=0o700)
            self.roots[role] = root
            HAOSDeployment(self.binding.desktop_id, role, BETA_ORIGIN,
                           "https://witness.example.test").write_new(root)
            (root / "card-journal").mkdir(mode=0o700)
            (root / "existing-data").write_bytes(b"untouched")
        self.enterContext(patch.object(haos_pair_setup, "DESKTOP", self.roots["desktop"]))
        self.enterContext(patch.object(haos_pair_setup, "PORTAL", self.roots["portal"]))
        self.enterContext(patch("portal.haos_card_provision.isolated_owned_login_image",
                                return_value=False))

    def test_prepare_both_separate_empty_schemas_and_preserve_existing_data(self):
        from distrikt.app.desktop_outbox import guard_path, read_guard

        desktop = prepare_empty_card_journal("desktop", **self.opts)
        portal = prepare_empty_card_journal("portal", **self.opts)
        self.assertEqual(desktop, self.roots["desktop"] / "card-journal")
        self.assertEqual(portal, self.roots["portal"] / "card-journal")
        desk_guard = read_guard(guard_path(desktop / "workspace"))
        self.assertEqual(desk_guard["state"]["stream_id"], self.opts["desktop_stream"])
        self.assertEqual(desk_guard["state"]["stream_sequence"], 0)
        self.assertNotIn(self.opts["receipt_key"].hex(), guard_path(desktop / "workspace").read_text())
        self.assertFalse((portal / ".d21-guard.json").exists())
        with closing(sqlite3.connect((portal / DB_NAME).as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT * FROM instance").fetchone(),
                             (self.binding.portal_id, self.binding.epoch_id, 0))
            for table in ("cards", "accounts", "b12_credentials", "d19_peer", "d21_state"):
                self.assertIsNone(db.execute("SELECT 1 FROM " + table).fetchone())
        for role, journal in (("desktop", desktop), ("portal", portal)):
            original = {x.relative_to(journal): x.read_bytes() for x in journal.rglob("*") if x.is_file()}
            with self.assertRaises(AccessDenied):
                prepare_empty_card_journal(role, **self.opts)
            self.assertEqual({x.relative_to(journal): x.read_bytes() for x in journal.rglob("*") if x.is_file()}, original)
            self.assertEqual((self.roots[role] / "existing-data").read_bytes(), b"untouched")

    def test_neither_fixture_mode_nor_foreign_deployment_can_prepare(self):
        with patch("portal.haos_card_provision.isolated_owned_login_image", return_value=True):
            with self.assertRaises(AccessDenied):
                prepare_empty_card_journal("desktop", **self.opts)
        opts = dict(self.opts, binding=Binding(str(uuid4()), self.binding.portal_id, self.binding.epoch_id,
                                              self.binding.desktop_pin, self.binding.portal_pin, "2.0.0"))
        with self.assertRaises(AccessDenied):
            prepare_empty_card_journal("portal", **opts)
        self.assertTrue(all(not list((root / "card-journal").iterdir()) for root in self.roots.values()))


if __name__ == "__main__":
    unittest.main()
