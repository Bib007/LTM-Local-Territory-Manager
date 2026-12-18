from dataclasses import replace
import unittest
from uuid import UUID

from portal.technical_audit import AuditRecordInvalid, TechnicalAudit


class TechnicalAuditTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        self.audit = self.codec(b"a" * 32)
        self.actor = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")

    def codec(self, key):
        return TechnicalAudit(key=key, retention_seconds=60, clock=lambda: self.now)

    def test_only_minimal_pseudonymous_identifiers(self):
        row = self.audit.issue("session.end", "revoked", actor_id=self.actor)
        self.assertNotIn(str(self.actor), repr(row))
        self.assertEqual(len(row.actor_ref), 64)
        self.assertEqual(self.audit.verify_current(row), row)
        self.assertEqual(self.audit.issue("session.end", "expired",
                                          actor_id=self.actor).actor_ref, row.actor_ref)
        self.assertNotEqual(self.codec(b"b" * 32).issue("session.end", "revoked",
                                                       actor_id=self.actor).actor_ref, row.actor_ref)

    def test_unknown_actor_for_generic_denial(self):
        row = self.audit.issue("passkey.verify", "denied")
        self.assertIsNone(self.audit.verify_current(row).actor_ref)

    def test_no_reason_payload_or_identity_strings(self):
        for event, result in (("loud user text", "denied"), ("passkey.verify", "private note"),
                              ("session.end", "verified")):
            with self.subTest(event=event), self.assertRaises(AuditRecordInvalid):
                self.audit.issue(event, result)
        with self.assertRaises(AuditRecordInvalid):
            self.audit.issue("passkey.verify", "denied", actor_id="fictional@example.test")
        with self.assertRaises(TypeError):
            self.audit.issue("passkey.verify", "denied", payload={"abc": 1})

    def test_edit_or_other_installation_key_cannot_verify(self):
        row = self.audit.issue("passkey.verify", "denied")
        for changed in (replace(row, outcome="accepted"), replace(row, utc_seconds=self.now - 1),
                        replace(row, actor_ref="0" * 64), replace(row, integrity="0" * 64)):
            with self.subTest(changed=changed), self.assertRaises(AuditRecordInvalid):
                self.audit.verify_current(changed)
        with self.assertRaises(AuditRecordInvalid):
            self.codec(b"b" * 32).verify_current(row)

    def test_future_and_exact_expiry_are_denied(self):
        row = self.audit.issue("peer.transport", "unavailable")
        self.now -= 1
        with self.assertRaises(AuditRecordInvalid):
            self.audit.verify_current(row)
        self.now += 60
        self.assertEqual(self.audit.verify_current(row), row)
        self.now += 1
        with self.assertRaises(AuditRecordInvalid):
            self.audit.verify_current(row)

    def test_no_implicit_or_unbounded_retention(self):
        for retention in (None, True, 0, 31 * 86400):
            with self.subTest(retention=retention), self.assertRaises(AuditRecordInvalid):
                TechnicalAudit(key=b"a" * 32, retention_seconds=retention, clock=lambda: self.now)
        with self.assertRaises(AuditRecordInvalid):
            self.codec(b"not-a-dedicated-key")


class AuditJournalTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from portal.technical_audit import AUDIT_SCHEMA, AuditJournal

        self.now = 1800000000
        self.audit = TechnicalAudit(key=b"j" * 32, retention_seconds=60, clock=lambda: self.now)
        self.journal = AuditJournal(self.audit, stream_id=UUID(int=1))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "fixture.sqlite3"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.db.execute(AUDIT_SCHEMA)
        self.db.execute("BEGIN IMMEDIATE")
        self.journal.initialize(self.db)
        self.db.commit()
        self.db.execute("BEGIN IMMEDIATE")

    def append(self):
        return self.journal.append(self.db, "passkey.verify", "denied")

    def test_persistence_restart_and_transaction_rollback(self):
        import sqlite3
        from contextlib import closing

        first = self.append()
        self.db.commit()
        self.db.execute("BEGIN IMMEDIATE")
        self.append()
        self.db.rollback()
        with closing(sqlite3.connect(self.path)) as reopened:
            reopened.execute("BEGIN")
            self.assertEqual(self.journal.current(reopened), (first,))

    def test_payload_edit_tail_removal_and_cross_stream_detected(self):
        import json
        from portal.technical_audit import AuditJournal

        self.append()
        _, rows = json.loads(self.db.execute("SELECT signed_state FROM technical_audit_state").fetchone()[0])
        alternate = AuditJournal(self.audit, stream_id=UUID(int=2))
        with self.assertRaises(AuditRecordInvalid):
            alternate.current(self.db)
        for edited in ([self.now, []], [self.now - 1, rows]):
            self.db.execute("UPDATE technical_audit_state SET signed_state=?",
                            (json.dumps(edited, separators=(",", ":")).encode(),))
            with self.assertRaises(AuditRecordInvalid):
                self.journal.current(self.db)

    def test_invalid_signed_rows_block_read_append_and_prune_even_after_expiry(self):
        from dataclasses import astuple

        first = list(astuple(self.append()))
        self.now += 1
        second = list(astuple(self.append()))
        saved_at = self.now
        self.now += 60
        # Simulate a faulty writer that sealed an inconsistent snapshot.
        for rows in ([first[:-1]], [first[:-1] + ["0" * 64]], [second, first],
                     [first, ["private note", *second[1:]]]):
            snapshot = self.journal._seal(saved_at, rows)
            self.db.execute("UPDATE technical_audit_state SET signed_state=?, integrity=?", snapshot)
            for operation, args in ((self.journal.current, (self.db,)),
                                    (self.journal.prune, (self.db,)), (self.append, ())):
                with self.subTest(operation=operation.__name__), self.assertRaises(AuditRecordInvalid) as exc:
                    operation(*args)
                self.assertNotIn("private note", str(exc.exception))
                self.assertEqual(self.db.execute(
                    "SELECT signed_state, integrity FROM technical_audit_state").fetchone(), snapshot)

    def test_append_prunes_only_expired_rows_and_preserves_same_second_order(self):
        expired = self.append()
        self.now += 1
        first = self.append()
        second = self.journal.append(self.db, "session.end", "expired")
        self.now += 59
        third = self.append()
        self.assertEqual(self.journal.current(self.db), (first, second, third))
        blob = self.db.execute("SELECT signed_state FROM technical_audit_state").fetchone()[0]
        self.assertNotIn(expired.integrity.encode(), blob)

    def test_erased_state_never_reinitialized_by_operation(self):
        self.db.execute("DELETE FROM technical_audit_state")
        with self.assertRaises(AuditRecordInvalid):
            self.append()

    def test_retention_and_regressed_write_clock(self):
        row = self.append()
        self.now += 60
        self.assertEqual(self.journal.current(self.db), ())
        self.journal.prune(self.db)
        blob = self.db.execute("SELECT signed_state FROM technical_audit_state").fetchone()[0]
        self.assertNotIn(row.integrity.encode(), blob)
        self.now -= 1
        with self.assertRaises(AuditRecordInvalid):
            self.append()

    def test_no_implicit_transaction_or_unexpired_eviction(self):
        from unittest.mock import patch

        first = self.append()
        with patch("portal.technical_audit._MAX_RECORDS", 1):
            with self.assertRaises(AuditRecordInvalid):
                self.append()
        self.assertEqual(self.journal.current(self.db), (first,))
        self.db.commit()
        with self.assertRaises(AuditRecordInvalid):
            self.journal.current(self.db)
