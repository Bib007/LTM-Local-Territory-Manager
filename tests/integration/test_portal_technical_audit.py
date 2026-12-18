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
