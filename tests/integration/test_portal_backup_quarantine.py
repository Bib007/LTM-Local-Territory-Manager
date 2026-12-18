"""Encrypted fixture copies are not authority to restore a live installation."""
from contextlib import closing
from datetime import datetime, timezone
from secrets import token_bytes
import sqlite3
import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from portal.account_administration import AccountAdministration, AccountCommand
from portal.config import PortalConfig
from portal.container.backup_probe import NONCE_SIZE, _open, _seal
from portal.fixture_login import local_fixture_login
from test_portal_content_encryption import Client


class BackupQuarantineTests(unittest.TestCase):
    def test_backup_copies_never_carry_browser_sessions_or_fresh_authority(self):
        class Clock:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

        key = AESGCM.generate_key(bit_length=256)

        def copy(db):
            with closing(sqlite3.connect(":memory:")) as snapshot:
                db.backup(snapshot)
                return _seal(snapshot.serialize(), key=key, nonce=token_bytes(NONCE_SIZE))

        with local_fixture_login(PortalConfig(mode="test", port=18790)) as auth:
            fixture = Clock()
            fixture.transport = auth.transport
            client = Client(fixture)
            client.begin()
            grant = client.send("auth.invitation.verify", {"invitation_token": auth.invitation})
            self.assertEqual(grant["kind"], "recovery_only")
            db = fixture.transport._db
            self.assertGreater(db.execute("SELECT COUNT(*) FROM temp.b11_sessions").fetchone()[0], 0)
            descriptor = fixture.transport.descriptor()
            identity = descriptor["installation_id"], descriptor["security_epoch_id"]
            admin = AccountAdministration(db)
            db.execute("BEGIN")
            try:
                prior = admin.state(auth.account_id)
            finally:
                db.execute("ROLLBACK")
            self.assertTrue(prior.enabled)
            earlier = copy(db)

            disable = AccountCommand("disable", auth.account_id, prior.publisher_id, 1, 2)
            guarded = AccountAdministration(db, verify_desktop=lambda c, i, e:
                                            c == disable and (i, e) == identity)
            db.execute("BEGIN IMMEDIATE")
            try:
                guarded.apply(disable)
                db.execute("COMMIT")
            finally:
                if db.in_transaction:
                    db.execute("ROLLBACK")
            later = copy(db)

        for snapshot, enabled, revision in ((earlier, True, 1), (later, False, 2)):
            with self.subTest(revision=revision), closing(sqlite3.connect(":memory:")) as restored:
                restored.deserialize(_open(snapshot, key=key))
                self.assertEqual(restored.execute("SELECT COUNT(*) FROM sqlite_temp_master").fetchone(), (0,))
                restored.execute("BEGIN")
                without_pairing = AccountAdministration(restored)
                state = without_pairing.state(auth.account_id)
                self.assertEqual((state.enabled, state.revision), (enabled, revision))
                self.assertIsNone(without_pairing.authorization(auth.account_id))
