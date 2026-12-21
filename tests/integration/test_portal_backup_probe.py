"""Private G40 probe; no installer, operational backup or live restore."""
from contextlib import closing, nullcontext
from secrets import token_bytes
import sqlite3
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from portal.container.backup_probe import HEADER, NONCE_SIZE, _fingerprint, _open, _seal, run
from portal.storage import development_store


class SyntheticBackupProbeTests(unittest.TestCase):
    def test_roundtrip_uses_full_fixture_without_exporting_data(self):
        actual = run()
        self.assertEqual(set(actual), {"synthetic_only", "counts", "envelope_sha256"})
        self.assertIs(actual["synthetic_only"], True)
        self.assertEqual(actual["counts"], {"groups": 6, "publishers": 126, "cards": 180})
        self.assertRegex(actual["envelope_sha256"], r"^[0-9a-f]{64}$")

    def test_g40_portal_snapshot_contains_committed_groups_only(self):
        from uuid import uuid4

        with development_store("load") as path, closing(sqlite3.connect(path)) as writer:
            committed = str(uuid4())
            pending = str(uuid4())
            writer.execute("INSERT INTO groups VALUES (?, ?)", (committed, "Fictional saved group"))
            writer.commit()
            writer.execute("INSERT INTO groups VALUES (?, ?)", (pending, "Fictional unsaved group"))
            self.assertTrue(writer.in_transaction)
            self.assertEqual(writer.execute("SELECT COUNT(*) FROM groups").fetchone(), (8,))

            # Reuse the production-shaped probe, with only the source factory
            # swapped for this disposable fictional database.
            with patch("portal.container.backup_probe.development_store",
                       side_effect=lambda mode: nullcontext(path)):
                snapshot = run()
            self.assertEqual(snapshot["counts"], {"groups": 7, "publishers": 126, "cards": 180})
            self.assertTrue(writer.in_transaction)
            self.assertEqual(writer.execute("SELECT COUNT(*) FROM groups").fetchone(), (8,))
            writer.rollback()
            self.assertEqual(writer.execute("SELECT group_id FROM groups WHERE group_id IN (?, ?)",
                                            (committed, pending)).fetchall(), [(committed,)])

    def test_fingerprint_detects_changes_outside_roster_data_and_ignores_temp(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE durable_receipts (value TEXT NOT NULL)")
            db.execute("INSERT INTO durable_receipts VALUES ('fictional acknowledgement')")
            original = _fingerprint(db)
            db.execute("CREATE TEMP TABLE runtime_only (value BLOB)")
            db.execute("INSERT INTO temp.runtime_only VALUES (?)", (token_bytes(32),))
            self.assertEqual(_fingerprint(db), original)
            db.execute("UPDATE durable_receipts SET value = 'different fictional acknowledgement'")
            self.assertNotEqual(_fingerprint(db), original)

    def test_envelope_separates_key_and_rejects_bad_inputs(self):
        key = AESGCM.generate_key(bit_length=256)
        data = b"fictional snapshot canary"
        envelope = _seal(data, key=key, nonce=token_bytes(NONCE_SIZE))
        self.assertNotIn(data, envelope)
        self.assertNotIn(key, envelope)
        self.assertEqual(_open(envelope, key=key), data)
        with self.assertRaises(InvalidTag):
            _open(envelope, key=AESGCM.generate_key(bit_length=256))
        with self.assertRaises(InvalidTag):
            _open(envelope[:-1] + bytes([envelope[-1] ^ 1]), key=key)
        for malformed in (b"other" + envelope, HEADER, envelope[:len(HEADER) + NONCE_SIZE]):
            with self.subTest(length=len(malformed)), self.assertRaises(ValueError):
                _open(malformed, key=key)
