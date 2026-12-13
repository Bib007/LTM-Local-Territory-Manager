"""B10 synthetic account state, B09 and transaction regressions."""
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from portal.access_policy import AccessDenied, AccessPolicy, Freshness, Session
from portal.account_administration import AccountAdministration, AccountCommand
from portal.fixtures import fixture_id, generate
from portal.storage import initialize_fresh, _migrate, MIGRATIONS

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


class AccountTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "synthetic.sqlite3"
        self.db = self.connect()
        initialize_fresh(self.db, generate("small"))
        self.install, self.epoch, _ = self.db.execute("SELECT * FROM instance").fetchone()
        self.a, self.b = (fixture_id("account", i) for i in (1, 2))
        self.p, self.q = (fixture_id("publisher", i) for i in (1, 2))
        self.g, self.h = (fixture_id("group", i) for i in (1, 2))
        self.approved = set()
        self.local = set()
        self.fresh = set()
        self.admin = self.service(self.db)
        self.local_admin, self.local_pub = (fixture_id(k, 3) for k in ("account", "publisher"))
        self.apply(AccountCommand("create", self.local_admin, self.local_pub, 0, 1))
        self.apply(AccountCommand("snapshot", self.local_admin, self.local_pub, 1, 1,
                                  role="administrator", group_id=self.g, enabled=True))

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=0.1)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def service(self, db):
        return AccountAdministration(db,
            verify_desktop=lambda c, i, e: (c, i, e) in self.approved,
            verify_local=lambda c, i, e: (c, i, e) in self.local,
            freshness_for=lambda state, i, e: Freshness(i, e, NOW - timedelta(minutes=1),
                NOW + timedelta(minutes=1), True) if (state, i, e) in self.fresh else None)

    def command(self, action, previous, revision, **kwargs):
        if action == "local_deny":
            kwargs.setdefault("actor_account_id", self.local_admin)
            kwargs.setdefault("actor_auth_revision", 1)
        return AccountCommand(action, self.a, self.p, previous, revision, **kwargs)

    def apply(self, c, *, approved=True):
        if approved:
            (self.local if c.action == "local_deny" else self.approved).add((c, self.install, self.epoch))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = self.admin.apply(c)
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def snapshot(self, previous, revision, *, role="publisher", group=None, enabled=True, action="snapshot"):
        return self.command(action, previous, revision, role=role, group_id=group or self.g, enabled=enabled)

    def create(self):
        self.apply(self.command("create", 0, 1))
        return self.apply(self.snapshot(1, 1))

    def actor(self, revision, *, allowed=True):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self.admin.state(self.a)
            self.fresh.add((state, self.install, self.epoch))
            session = Session(self.a, self.p, self.install, self.epoch, revision, "authenticated")
            policy = AccessPolicy(self.db, self.admin, clock=lambda: NOW)
            if allowed:
                auth, _ = policy._actor(session)
                self.assertEqual(auth.revision, revision)
                return auth
            with self.assertRaises(AccessDenied):
                policy._actor(session)
        finally:
            self.db.execute("ROLLBACK")

    def denied(self, command, **kwargs):
        with self.assertRaises(AccessDenied):
            self.apply(command, **kwargs)

    def test_create_duplicates_binding_and_unauthorized(self):
        create = self.command("create", 0, 1)
        self.denied(create, approved=False)
        pending = self.apply(create)
        self.assertFalse(pending.enabled)
        self.actor(1, allowed=False)
        self.denied(create)
        self.denied(replace(create, account_id=self.b))
        self.denied(replace(create, publisher_id=self.q))
        self.denied(replace(self.snapshot(1, 1), publisher_id=self.q))
        self.denied(self.snapshot(1, 1), approved=False)
        self.apply(self.snapshot(1, 1))
        self.actor(1)
        self.denied(self.snapshot(1, 2, role="administrator"), approved=False)
        self.denied(self.command("disable", 1, 2), approved=False)

    def test_disable_stale_snapshot_and_explicit_reactivation(self):
        self.create()
        self.apply(self.command("disable", 1, 2))
        self.actor(1, allowed=False)
        self.actor(2, allowed=False)
        self.denied(self.snapshot(2, 1))
        self.denied(self.snapshot(2, 2))
        self.denied(self.snapshot(2, 3))
        self.denied(self.snapshot(2, 3, action="reactivate"), approved=False)
        self.apply(self.snapshot(2, 3, action="reactivate"))
        self.actor(1, allowed=False)
        self.actor(2, allowed=False)
        self.actor(3)
        self.denied(self.command("disable", 1, 2))

    def test_local_deny_precedence_and_independent_authority(self):
        self.create()
        deny = self.command("local_deny", 1, 1)
        self.approved.add((deny, self.install, self.epoch))
        self.denied(deny, approved=False)
        self.apply(deny)
        self.actor(1, allowed=False)
        self.apply(self.snapshot(1, 2, role="administrator"))
        self.apply(self.command("disable", 2, 3))
        state = self.apply(self.snapshot(3, 4, action="reactivate"))
        self.assertTrue(state.local_deny)
        self.assertFalse(state.enabled)
        self.actor(4, allowed=False)
        # Reopen the file; local deny is durable, not an in-memory flag.
        other = self.connect()
        other.execute("BEGIN IMMEDIATE")
        self.assertTrue(self.service(other).state(self.a).local_deny)
        other.execute("ROLLBACK")

    def test_group_change_revocation_and_freshness(self):
        self.create()
        self.actor(1)
        state = self.apply(self.snapshot(1, 2, role="group_assistant", group=self.h))
        self.assertEqual(state.group_id, self.h)
        self.assertEqual(self.db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                        (self.p,)).fetchone()[0], self.h)
        self.db.execute("BEGIN IMMEDIATE")
        self.assertIsNone(self.admin.authorization(self.a))  # old proof not fresh for new revision
        self.db.execute("ROLLBACK")
        self.actor(1, allowed=False)
        self.assertEqual(self.actor(2).role, "group_assistant")
        self.apply(self.command("revoke", 2, 3, reason="group_changed"))
        self.actor(2, allowed=False)
        self.actor(3, allowed=False)
        self.denied(self.snapshot(3, 3))
        self.apply(self.snapshot(3, 4, group=self.g))
        self.actor(4)

    def test_pending_revoke_blocks_same_revision_snapshot(self):
        self.apply(self.command("create", 0, 1))
        self.apply(self.command("revoke", 1, 2, reason="role_changed"))
        self.denied(self.snapshot(2, 2))
        self.apply(self.snapshot(2, 3))
        self.actor(3)

    def test_b09_rejects_cached_authorization_even_with_old_freshness(self):
        self.create()
        old = self.actor(1)

        class Cached:
            def authorization(self, account_id):
                return old

        self.apply(self.snapshot(1, 2, group=self.h))
        self.db.execute("BEGIN IMMEDIATE")
        policy = AccessPolicy(self.db, Cached(), clock=lambda: NOW)
        for revision in (1, 2):
            session = Session(self.a, self.p, self.install, self.epoch, revision, "authenticated")
            with self.assertRaises(AccessDenied):
                policy._actor(session)
        self.db.execute("ROLLBACK")
        fresh = self.actor(2)
        old = fresh
        self.apply(self.command("local_deny", 2, 2))
        self.db.execute("BEGIN IMMEDIATE")
        with self.assertRaises(AccessDenied):
            AccessPolicy(self.db, Cached(), clock=lambda: NOW)._actor(
                Session(self.a, self.p, self.install, self.epoch, 2, "authenticated"))
        self.db.execute("ROLLBACK")

    def test_concurrent_writers_and_rollback(self):
        self.create()
        change = self.snapshot(1, 2, role="group_overseer", group=self.h)
        race = self.command("disable", 1, 2)
        self.approved.update((c, self.install, self.epoch) for c in (change, race))
        other = self.connect()
        self.db.execute("BEGIN IMMEDIATE")
        self.admin.apply(change)
        other.execute("BEGIN")
        with self.assertRaises(sqlite3.OperationalError):
            self.service(other).apply(race)
        other.execute("ROLLBACK")
        self.db.execute("COMMIT")
        self.denied(race)
        self.actor(2)
        # Outer rollback restores account, group, and revision together.
        undo = self.snapshot(2, 3, group=self.g)
        self.approved.add((undo, self.install, self.epoch))
        self.db.execute("BEGIN IMMEDIATE")
        self.admin.apply(undo)
        self.db.execute("ROLLBACK")
        self.assertEqual(self.actor(2).group_id, self.h)
        # Failed command leaves caller transaction usable, with no partial state.
        invalid = self.snapshot(2, 3, group=fixture_id("group", 99))
        self.approved.add((invalid, self.install, self.epoch))
        self.db.execute("BEGIN IMMEDIATE")
        with self.assertRaises(AccessDenied):
            self.admin.apply(invalid)
        self.assertEqual(self.admin.state(self.a).revision, 2)
        self.db.execute("COMMIT")

    def inconsistent_access_denied(self, revision):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(AccessDenied):
                self.admin.authorization(self.a)
            with self.assertRaises(AccessDenied):
                AccessPolicy(self.db, self.admin, clock=lambda: NOW)._actor(
                    Session(self.a, self.p, self.install, self.epoch, revision, "authenticated"))
        finally:
            self.db.execute("ROLLBACK")

    def test_group_mismatch_allows_only_verified_restriction(self):
        self.create()
        self.actor(1)
        self.db.execute("UPDATE publishers SET group_id=? WHERE publisher_id=?", (self.h, self.p))
        self.inconsistent_access_denied(1)
        self.denied(self.snapshot(1, 2, group=self.h))
        self.denied(self.snapshot(1, 2, group=self.h, action="reactivate"))
        deny = self.command("local_deny", 1, 1)
        self.denied(deny, approved=False)
        self.denied(replace(deny, publisher_id=self.q))
        self.denied(replace(deny, expected_revision=0))
        state = self.apply(deny)
        self.assertTrue(state.local_deny)
        self.assertFalse(state.enabled)
        self.assertEqual(state.revision, 1)
        self.assertEqual(state.group_id, self.g)
        self.assertEqual(self.db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                        (self.p,)).fetchone()[0], self.h)
        self.inconsistent_access_denied(1)
        # Close and reopen the connection, retaining the group mismatch.
        self.db.close()
        self.db = self.connect()
        self.admin = self.service(self.db)
        self.assertEqual(self.db.execute("SELECT local_deny FROM account_authorization WHERE account_id=?",
                                        (self.a,)).fetchone(), (1,))
        self.inconsistent_access_denied(1)
        # An authorized newer disable works without repairing the group.
        self.apply(self.command("disable", 1, 2))
        self.inconsistent_access_denied(2)
        self.db.execute("UPDATE publishers SET group_id=? WHERE publisher_id=?", (self.g, self.p))
        self.denied(self.snapshot(2, 3))
        self.assertFalse(self.apply(self.snapshot(2, 3, action="reactivate")).enabled)
        self.actor(3, allowed=False)

    def test_effective_status_mismatch_emergency_disable_and_rollback(self):
        self.create()
        self.actor(1)
        # Active account with incorrectly disabled effective status.
        self.db.execute("UPDATE accounts SET enabled=0 WHERE account_id=?", (self.a,))
        self.inconsistent_access_denied(1)
        self.denied(self.snapshot(1, 2))
        emergency = self.command("revoke", 1, 2, reason="emergency")
        self.denied(emergency, approved=False)
        self.denied(replace(emergency, publisher_id=self.q))
        self.denied(replace(emergency, revision=1))
        self.approved.add((emergency, self.install, self.epoch))
        self.db.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.admin.apply(emergency).state, "disabled")
        self.db.execute("ROLLBACK")
        self.assertEqual(self.db.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                                        (self.a,)).fetchone(), (1, 0))
        self.assertEqual(self.db.execute("SELECT state FROM account_authorization WHERE account_id=?",
                                        (self.a,)).fetchone(), ("active",))
        self.inconsistent_access_denied(1)
        self.apply(emergency)
        # Inverse mismatch: disabled state with incorrectly enabled bit.
        self.db.execute("UPDATE accounts SET enabled=1 WHERE account_id=?", (self.a,))
        self.inconsistent_access_denied(2)
        self.denied(self.snapshot(2, 3, action="reactivate"))
        deny = self.command("local_deny", 2, 2)
        self.local.add((deny, self.install, self.epoch))
        self.db.execute("BEGIN IMMEDIATE")
        self.assertTrue(self.admin.apply(deny).local_deny)
        self.db.execute("ROLLBACK")
        self.assertEqual(self.db.execute("SELECT enabled FROM accounts WHERE account_id=?",
                                        (self.a,)).fetchone(), (1,))
        self.assertEqual(self.db.execute("SELECT local_deny FROM account_authorization WHERE account_id=?",
                                        (self.a,)).fetchone(), (0,))
        self.apply(deny)
        self.actor(2, allowed=False)

    def test_missing_verifier_no_transaction_and_legacy_upgrade(self):
        self.create()
        with self.assertRaises(AccessDenied):
            self.admin.state(self.a)
        self.db.execute("BEGIN IMMEDIATE")
        default = AccountAdministration(self.db)
        self.assertIsNone(default.authorization(self.a))
        with self.assertRaises(AccessDenied):
            default.apply(self.command("disable", 1, 2))
        self.db.execute("ROLLBACK")
        legacy = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(legacy.close)
        initialize_fresh(legacy, generate("small"), target=2)
        legacy.execute("INSERT INTO accounts VALUES (?,?,7,1)", (self.a, self.p))
        legacy.execute("INSERT INTO accounts VALUES (?,?,4,0)", (self.b, self.q))
        legacy.execute("""INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                       (fixture_id("loan", 1), fixture_id("card", 1), self.p, self.a,
                        "own_physical_loan", None, 1, 1, 1, 7, "2026-07-01", "2026-07-01"))
        loans = legacy.execute("SELECT * FROM assignments").fetchall()
        # _migrate intentionally accepts only DELETE journal for an existing DB;
        # use a separate actual file for the version-2 upgrade.
        legacy_path = Path(self.temp.name) / "legacy.sqlite3"
        disk = sqlite3.connect(legacy_path, isolation_level=None)
        self.addCleanup(disk.close)
        legacy.backup(disk)
        # Simulate failure after DDL and quarantine UPDATE in the same migration.
        bad = Path(self.temp.name) / "bad003.sql"
        bad.write_bytes(MIGRATIONS[2].read_bytes() + b"CREATE TABLE accounts (id INTEGER);\n")
        with patch("portal.storage.MIGRATIONS", (*MIGRATIONS[:2], bad)):
            with self.assertRaises(sqlite3.Error):
                _migrate(disk, fresh=False)
        self.assertEqual(disk.execute("PRAGMA user_version").fetchone(), (2,))
        self.assertEqual(disk.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                                      (self.a,)).fetchone(), (7, 1))
        self.assertIsNone(disk.execute("SELECT name FROM sqlite_schema WHERE name='account_authorization'").fetchone())
        _migrate(disk, fresh=False)
        disk.execute("BEGIN IMMEDIATE")
        self.assertIsNone(AccountAdministration(disk).authorization(self.a))
        self.assertEqual(disk.execute("SELECT publisher_id,auth_revision,enabled FROM accounts WHERE account_id=?",
                                      (self.a,)).fetchone(), (self.p, 7, 0))
        self.assertEqual(disk.execute("SELECT publisher_id,auth_revision,enabled FROM accounts WHERE account_id=?",
                                      (self.b,)).fetchone(), (self.q, 4, 0))
        self.assertEqual(disk.execute("SELECT * FROM assignments").fetchall(), loans)
        self.assertEqual(disk.execute("SELECT count(*) FROM account_authorization").fetchone(), (0,))
        # Even authorized emergency operations never adopt an unmanaged binding.
        admin = AccountAdministration(disk, verify_desktop=lambda c,i,e: True,
                                      verify_local=lambda c,i,e: True)
        admin.apply(AccountCommand("create", self.local_admin, self.local_pub, 0, 1))
        admin.apply(AccountCommand("snapshot", self.local_admin, self.local_pub, 1, 1,
                                   role="administrator", group_id=self.g, enabled=True))
        admin.apply(self.command("local_deny", 7, 7))
        admin.apply(self.command("disable", 7, 8))
        self.assertIsNone(admin.state(self.a))
        self.assertEqual(disk.execute("SELECT state,local_deny FROM account_authorization WHERE account_id=?",
                                      (self.a,)).fetchone(), ("unmanaged", 1))
        for command in (self.snapshot(8, 9), self.snapshot(8, 9, action="reactivate"),
                        self.command("create", 0, 9)):
            with self.assertRaises(AccessDenied):
                admin.apply(command)
        self.assertEqual(disk.execute("SELECT * FROM assignments").fetchall(), loans)
        disk.execute("COMMIT")


if __name__ == "__main__":
    unittest.main()
