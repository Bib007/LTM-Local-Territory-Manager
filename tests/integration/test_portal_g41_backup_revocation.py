"""Private restore rehearsal for an already-revoked, fictional Portal account."""
from contextlib import closing
from secrets import token_bytes
import sqlite3
import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from portal.container.backup_probe import NONCE_SIZE, _open, _seal
from test_portal_content_encryption import Client, Fixture, keys, payload


def restore_fixture_to_blank_file(fixture):
    backup_key = AESGCM.generate_key(bit_length=256)
    with closing(sqlite3.connect(":memory:")) as copy:
        fixture.db.backup(copy)
        envelope = _seal(copy.serialize(), key=backup_key, nonce=token_bytes(NONCE_SIZE))

    # Create a separate empty SQLite file, leaving the source untouched.
    original_path = fixture.path
    restored_path = original_path.with_name("restored-fictional.sqlite3")
    with closing(sqlite3.connect(":memory:")) as opened, closing(sqlite3.connect(restored_path)) as empty:
        opened.deserialize(_open(envelope, key=backup_key))
        opened.backup(empty)
    fixture.path = restored_path
    fixture.restart()
    return original_path


class BackupRevocationTests(unittest.TestCase):
    def test_g41_active_fixture_account_can_sign_in_after_restore_without_duplicate_receipts(self):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        client = Client(fixture).login()
        self.assertEqual(client.send("cards.claim", payload("fictional saved action"))["status"], "committed")
        receipts = fixture.db.execute("SELECT * FROM test_receipts ORDER BY request_id").fetchall()
        self.assertEqual(len(receipts), 1)

        replacement = keys()
        fixture.transport.rotate_keys(replacement)
        fixture.server = replacement
        source = restore_fixture_to_blank_file(fixture)
        self.assertEqual(fixture.count("temp.b11_sessions"), 0)
        self.assertEqual(fixture.count("temp.b62_bindings"), 0)
        self.assertEqual(fixture.db.execute("SELECT * FROM test_receipts").fetchall(), receipts)

        active = Client(fixture).login()
        self.assertNotEqual(active.session, client.session)
        self.assertEqual(active.send("cards.claim", payload("fictional new action"))["status"], "committed")
        after = fixture.db.execute("SELECT * FROM test_receipts ORDER BY request_id").fetchall()
        self.assertEqual(len(after), 2)
        self.assertEqual(after.count(receipts[0]), 1)
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            self.assertEqual(original.execute("SELECT * FROM test_receipts").fetchall(), receipts)

    def test_post_revocation_backup_keeps_receipt_and_does_not_restore_access(self):
        fixture = Fixture()
        self.addCleanup(fixture.close)
        client = Client(fixture).login()
        action = client.prepare("cards.claim", payload())
        accepted = client.open(client.wire(action), action)
        self.assertEqual(accepted["status"], "committed")
        old_descriptor = client.d
        stale = client.seal(client.prepare("cards.claim", payload()))
        stale_cookie = client.token

        replacement = keys()
        fixture.transport.rotate_keys(replacement)
        fixture.server = replacement
        fixture.change("disable", 1, 2)
        checked_tables = ("accounts", "b62_server_keys", "b62_domain_requests", "test_receipts")
        expected = {name: fixture.db.execute(f"SELECT * FROM {name}").fetchall() for name in checked_tables}
        self.assertEqual(len(expected["test_receipts"]), 1)

        original_path = restore_fixture_to_blank_file(fixture)
        self.assertTrue(original_path.is_file())
        self.assertEqual(fixture.count("temp.b11_sessions"), 0)
        self.assertEqual(fixture.count("temp.b62_bindings"), 0)
        self.assertNotEqual(fixture.transport.descriptor()["encryption_kid"], old_descriptor["encryption_kid"])
        denied = fixture.transport.exchange(fixture.origin, stale_cookie, stale)
        self.assertFalse(denied.encrypted)
        self.assertEqual(denied.status, 400)

        restored_client = Client(fixture)
        restored_client.begin()
        response = restored_client.send("auth.complete", {"assertion": "SYNTHETIC_ASSERTION_CANARY"})
        self.assertNotEqual((response or {}).get("kind"), "authenticated")
        self.assertEqual({name: fixture.db.execute(f"SELECT * FROM {name}").fetchall()
                          for name in checked_tables}, expected)
        self.assertEqual(fixture.calls, 1)
