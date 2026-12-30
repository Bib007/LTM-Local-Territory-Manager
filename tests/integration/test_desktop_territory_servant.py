"""A congregation contact is roster information, not an access grant."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from haos_publisher_selection import reviewed_portal_role
from store import Store


class TerritoryServantTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "workspace"
        self.store = Store(self.root)
        self.addCleanup(lambda: self.store.close())

    def test_two_contacts_can_share_a_group_but_gain_no_portal_privileges(self):
        first = self.store.mutate("publisher.save", {
            "name": "TEST-Ada", "group": "TEST-Nord", "group_role": "territory_servant",
        })["id"]
        second = self.store.mutate("publisher.save", {
            "name": "TEST-Bo", "group": "TEST-Nord", "group_role": "territory_servant",
        })["id"]
        self.store.close()
        self.store = Store(self.root)
        for publisher_id in (first, second):
            person = self.store.require("publishers", publisher_id)
            self.assertEqual(person["group_role"], "territory_servant")
            with patch("haos_publisher_selection._reviewed_fictional_workspace", return_value=True):
                self.assertEqual(reviewed_portal_role(self.store, person), "publisher")
        self.store.mutate("publisher.save", {
            "name": "TEST-Overseer", "group": "TEST-Nord", "group_role": "overseer",
        })
        with self.assertRaisesRegex(ValueError, "samme gruppefunktion"):
            self.store.mutate("publisher.save", {
                "name": "TEST-Another", "group": "TEST-Nord", "group_role": "overseer",
            })

    def test_restore_does_not_confuse_two_congregation_contacts(self):
        contact = {"name": "Fiktiv Ada", "group": "", "group_role": "territory_servant", "pioneer": False}
        first = self.store.mutate("publisher.save", contact)["id"]
        deleted = self.store.mutate("delete", {
            "module": "publishers", "id": first, "confirmation": "SLET FORKYNDER", "expected": contact,
        })
        self.store.mutate("publisher.save", {**contact, "name": "Fiktiv Bo"})
        self.store.mutate("restore", {"batch": deleted["batch"]})
        self.assertEqual(self.store.require("publishers", first)["group_role"], "territory_servant")

    def test_import_can_record_two_contacts_without_a_service_group(self):
        preview = self.store.mutate("setup.publisher-import.preview", {
            "name": "fiktiv.csv",
            "content": "navn;tjenestegruppe;gruppefunktion\nFiktiv Ada;;Distriktstjener\nFiktiv Bo;;Distriktstjener\n",
        })
        self.assertEqual(preview["errors"], [])
        self.assertEqual(preview["invalid"], 0)
        self.store.mutate("setup.publisher-import.apply", {
            "token": preview["token"], "confirm": "IMPORTÉR GRUPPER",
        })
        self.assertEqual([x["group_role"] for x in self.store.all("publishers")],
                         ["territory_servant", "territory_servant"])
