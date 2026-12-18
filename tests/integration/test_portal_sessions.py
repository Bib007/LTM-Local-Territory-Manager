"""B11 synthetic internal boundary; never installs real authentication."""
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from portal.access_policy import AccessDenied, Freshness
from portal.account_administration import AccountAdministration, AccountCommand
from portal.fixtures import fixture_id, generate
from portal.session_security import (
    SessionSecurity, Request, VerifiedBinding, RateLimited, cookie_header,
    clear_cookie_header, SECURITY_HEADERS,
)
from portal.storage import initialize_fresh

ORIGIN = "https://portal.example.invalid"


class SessionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "portal.sqlite3"
        self.db = self.connect()
        initialize_fresh(self.db, generate("small"))
        self.i, self.e, _ = self.db.execute("SELECT * FROM instance").fetchone()
        self.a, self.p, self.g = (fixture_id(k, 1) for k in ("account", "publisher", "group"))
        self.client = fixture_id("client", 1)
        self.now = 0
        self.utc = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        self.fresh_until = self.utc + timedelta(days=1)
        self.proofs = {}
        self.client_proofs = set()
        self.admin = self.authority(self.db)
        self.change(self.db, "create", 0, 1)
        self.change(self.db, "snapshot", 1, 1, role="publisher", group_id=self.g, enabled=True)
        self.local_admin, local_pub = (fixture_id(k, 3) for k in ("account", "publisher"))
        self.db.execute("BEGIN IMMEDIATE")
        self.admin.apply(AccountCommand("create", self.local_admin, local_pub, 0, 1))
        self.admin.apply(AccountCommand("snapshot", self.local_admin, local_pub, 1, 1,
                                        role="administrator", group_id=self.g, enabled=True))
        self.db.execute("COMMIT")
        self.service = self.new_service(self.db)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=.1, check_same_thread=False)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def authority(self, db):
        return AccountAdministration(db, verify_desktop=lambda c,i,e: True,
            verify_local=lambda c,i,e: True,
            freshness_for=lambda state,i,e: Freshness(i,e,self.utc-timedelta(seconds=1),
                                                       self.fresh_until,True))

    def change(self, db, action, previous, revision, **kw):
        if action == "local_deny":
            kw.update(actor_account_id=self.local_admin, actor_auth_revision=1)
        db.execute("BEGIN IMMEDIATE")
        try:
            self.authority(db).apply(AccountCommand(action,self.a,self.p,previous,revision,**kw))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def new_service(self, db, **overrides):
        def proof(ctx, evidence):
            return self.proofs.pop((ctx.session_id, evidence), None)
        def client(ctx, operation, body, evidence):
            key = (ctx.session_id, ctx.client_id, operation, body, evidence)
            if key not in self.client_proofs:
                return False
            self.client_proofs.remove(key)
            return True
        args = dict(origin=ORIGIN, verify_passkey=proof, verify_recovery=proof,
                    challenge=lambda ctx,e: ctx.kind, verify_client=client,
                    monotonic=lambda: self.now, clock=lambda: self.utc)
        args.update(overrides)
        return SessionSecurity(db,self.authority(db),**args)

    def test_ordinary_writer_stays_out_of_a_marked_fixture_directory(self):
        sidecar = self.path.with_name(".d21-pending.json")
        sidecar.write_text("fictional pending fixture", encoding="utf-8")
        with self.assertRaises(AccessDenied):
            self.new_service(self.connect())
        with self.assertRaises(AccessDenied):
            self.service.start(ORIGIN)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM temp.b11_sessions").fetchone(), (0,))

    def advance(self, seconds):
        self.now += seconds
        self.utc += timedelta(seconds=seconds)

    def request(self, secret, evidence=None, origin=ORIGIN):
        return Request(origin,secret.token,secret.csrf,evidence)

    def context_id(self, secret):
        digest = self.service._digest(b"session:",secret.token)
        return self.db.execute("SELECT session_id FROM temp.b11_sessions WHERE token_hash=?",
                               (digest,)).fetchone()[0]

    def bind(self, secret, *, recovery=False, revision=1):
        evidence = object()
        self.proofs[(self.context_id(secret),evidence)] = VerifiedBinding(
            self.a,self.p,self.i,self.e,revision,None if recovery else self.client,
            self.utc+timedelta(minutes=10) if recovery else None)
        return self.request(secret,evidence)

    def login(self, revision=1):
        pre = self.service.start(ORIGIN)
        return pre,self.service.complete(self.bind(pre,revision=revision))

    def client_request(self, secret, operation="read", body=b""):
        evidence = object()
        self.client_proofs.add((self.context_id(secret),self.client,operation,body,evidence))
        return self.request(secret,evidence)

    def read(self, request):
        return self.service.protected(request,"read",b"",lambda policy,session,body: policy._actor(session)[0].revision)

    def test_fixation_rotation_logout_and_stolen_token(self):
        pre, auth = self.login()
        self.assertNotEqual(pre.token,auth.token)
        self.assertNotEqual(pre.csrf,auth.csrf)
        with self.assertRaises(AccessDenied):
            self.service.options(self.request(pre))
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))  # stolen cookie AND CSRF, no client proof
        valid = self.client_request(auth)
        self.assertEqual(self.read(valid),1)
        with self.assertRaises(AccessDenied):
            self.read(valid)  # consumed client proof
        old_id = self.context_id(auth)
        old_proof = self.client_request(auth)
        rotated = self.service.rotate(self.client_request(auth,"rotate"))
        self.assertNotEqual(auth.token,rotated.token)
        self.assertNotEqual(old_id,self.context_id(rotated))
        with self.assertRaises(AccessDenied):
            self.read(replace(old_proof,token=rotated.token,csrf=rotated.csrf))
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))
        self.assertEqual(self.read(self.client_request(rotated)),1)
        self.assertEqual(self.service.logout(self.client_request(rotated,"logout")),clear_cookie_header())
        with self.assertRaises(AccessDenied):
            self.read(self.request(rotated))

    def test_csrf_origin_and_exact_client_proof(self):
        _, auth = self.login()
        req = self.client_request(auth)
        for bad in (replace(req,csrf="x"*43),replace(req,origin="https://evil.invalid"),
                    replace(req,origin="null"),replace(req,origin="")):
            with self.assertRaises(AccessDenied):
                self.read(bad)
        with self.assertRaises(AccessDenied):
            self.service.protected(req,"write",b"changed",lambda *a: self.fail("unauthorized handler"))
        self.assertEqual(self.read(req),1)
        self.assertNotIn(auth.token,repr(auth))
        self.assertNotIn(auth.csrf,repr(req))
        cookie = cookie_header(auth.token)
        for flag in ("Secure","HttpOnly","SameSite=Strict","Path=/"):
            self.assertIn(flag,cookie)
        self.assertNotIn("Domain=",cookie)
        self.assertIn("Max-Age=0",clear_cookie_header())
        self.assertEqual(SECURITY_HEADERS["Cache-Control"],"no-store")

    def test_idle_absolute_and_freshness_cap(self):
        _, auth = self.login()
        self.advance(1800)
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))
        _, auth = self.login()
        for _ in range(24):
            self.advance(1700)
            auth = self.service.rotate(self.client_request(auth,"rotate"))
        self.advance(2400)
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))
        self.fresh_until = self.utc+timedelta(seconds=30)
        _, auth = self.login()
        self.advance(30)
        self.fresh_until = self.utc+timedelta(days=1)
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))  # later proof cannot revive old token

    def test_recovery_pre_auth_and_no_verifier(self):
        _, existing = self.login()
        pre = self.service.start(ORIGIN)
        self.assertEqual(self.service.options(self.request(pre)),"pre_auth")
        with self.assertRaises(AccessDenied):
            self.read(self.request(pre))
        with self.assertRaises(AccessDenied):
            self.service.complete(self.request(pre))
        recovery = self.service.recover(self.bind(pre,recovery=True))
        self.assertEqual(self.service.options(self.request(recovery)),"recovery_only")
        with self.assertRaises(AccessDenied):
            self.read(self.request(recovery))
        with self.assertRaises(AccessDenied):
            self.read(self.request(existing))
        with self.assertRaises(AccessDenied):
            self.service.complete(self.request(recovery))
        auth = self.service.complete(self.bind(recovery))
        self.assertEqual(self.read(self.client_request(auth)),1)
        self.advance(60)
        pre = self.service.start(ORIGIN)
        recovery = self.service.recover(self.bind(pre,recovery=True))
        self.advance(600)
        with self.assertRaises(AccessDenied):
            self.service.options(self.request(recovery))
        other = self.connect()
        default = self.new_service(other,verify_passkey=None,verify_client=None)
        pre = default.start(ORIGIN)
        with self.assertRaises(AccessDenied):
            default.complete(self.request(pre))

    def test_rate_limit_failed_proofs_and_restart(self):
        pre = self.service.start(ORIGIN)
        for _ in range(5):
            with self.assertRaises(AccessDenied):
                self.service.complete(self.request(pre))
        with self.assertRaises(RateLimited):
            self.service.complete(self.request(pre))
        self.advance(60)
        auth = self.service.complete(self.bind(pre))
        self.assertEqual(self.read(self.client_request(auth)),1)
        # Main-only backup cannot contain the live temp session table.
        copy = sqlite3.connect(":memory:")
        self.addCleanup(copy.close)
        self.db.backup(copy)
        self.assertIsNone(copy.execute("SELECT name FROM sqlite_schema WHERE name='b11_sessions'").fetchone())
        self.db.close()
        self.db = self.connect()
        self.service = self.new_service(self.db)
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))

    def test_b10_revocation_and_epoch(self):
        _, auth = self.login()
        other = self.connect()
        self.change(other,"snapshot",1,2,role="group_overseer",group_id=self.g,enabled=True)
        with self.assertRaises(AccessDenied):
            self.read(self.client_request(auth))
        _, current = self.login(2)
        self.change(other,"disable",2,3)
        with self.assertRaises(AccessDenied):
            self.read(self.client_request(current))
        self.change(other,"reactivate",3,4,role="publisher",group_id=self.g,enabled=True)
        _, current = self.login(4)
        self.change(other,"local_deny",4,4)
        with self.assertRaises(AccessDenied):
            self.read(self.client_request(current))
        # Epoch change invalidates even anonymous contexts.
        pre = self.service.start(ORIGIN)
        other.execute("UPDATE instance SET epoch_id=?",(fixture_id("epoch",99),))
        with self.assertRaises(AccessDenied):
            self.service.options(self.request(pre))

    def test_writer_race_and_rollback(self):
        _, auth = self.login()
        other = self.connect()
        req = self.client_request(auth,"mutate")
        def handler(policy,session,body):
            policy._actor(session)
            with self.assertRaises(sqlite3.OperationalError):
                self.change(other,"disable",1,2)
            self.db.execute("UPDATE cards SET card_revision=2")
            raise RuntimeError("synthetic rollback")
        with self.assertRaises(RuntimeError):
            self.service.protected(req,"mutate",b"",handler)
        self.assertEqual(self.db.execute("SELECT DISTINCT card_revision FROM cards").fetchall(),[(1,)])
        self.change(other,"disable",1,2)
        with self.assertRaises(AccessDenied):
            self.service.protected(self.client_request(auth,"mutate"),"mutate",b"",
                                   lambda *a: self.fail("revoked mutation"))

    def delayed(self, callback, seconds, *, change=None):
        def slow(*args):
            result = callback(*args)
            # A transactional marker proves verifier work rolls back on expiry.
            self.db.execute("UPDATE cards SET card_revision=2")
            self.advance(seconds)
            if change is not None:
                change()
            return result
        return slow

    def assert_callback_rollback(self, action):
        before = self.db.execute("SELECT * FROM temp.b11_sessions ORDER BY session_id").fetchall()
        with self.assertRaises(AccessDenied):
            action()
        self.assertEqual(self.db.execute("SELECT DISTINCT card_revision FROM cards").fetchall(), [(1,)])
        self.assertEqual(self.db.execute("SELECT * FROM temp.b11_sessions ORDER BY session_id").fetchall(), before)
        self.assertFalse(self.db.in_transaction)

    def test_pre_auth_expiry_during_verifiers(self):
        for method, callback in (("complete", "_verify_passkey"), ("recover", "_verify_recovery"),
                                 ("options", "_challenge")):
            with self.subTest(method=method):
                pre = self.service.start(ORIGIN)
                self.advance(299)
                req = (self.request(pre) if method == "options" else
                       self.bind(pre, recovery=method == "recover"))
                original = getattr(self.service, callback)
                setattr(self.service, callback, self.delayed(original, 1))
                try:
                    self.assert_callback_rollback(lambda: getattr(self.service, method)(req))
                finally:
                    setattr(self.service, callback, original)

    def test_recovery_grant_expiry_during_verifiers(self):
        # Grant expires before the still-live pre-auth context.
        pre = self.service.start(ORIGIN)
        req = self.bind(pre, recovery=True)
        key = (self.context_id(pre), req.evidence)
        self.proofs[key] = replace(self.proofs[key], expires_at=self.utc + timedelta(seconds=1))
        original = self.service._verify_recovery
        self.service._verify_recovery = self.delayed(original, 1)
        self.assert_callback_rollback(lambda: self.service.recover(req))
        self.service._verify_recovery = original
        for method, callback in (("complete", "_verify_passkey"), ("options", "_challenge")):
            with self.subTest(method=method):
                pre = self.service.start(ORIGIN)
                recovery = self.service.recover(self.bind(pre, recovery=True))
                self.advance(599)
                req = self.bind(recovery) if method == "complete" else self.request(recovery)
                original = getattr(self.service, callback)
                setattr(self.service, callback, self.delayed(original, 1))
                try:
                    self.assert_callback_rollback(lambda: getattr(self.service, method)(req))
                finally:
                    setattr(self.service, callback, original)

    def test_authenticated_idle_and_absolute_expiry_during_verification(self):
        for operation, column in (("read", "idle_until"), ("rotate", "absolute_until")):
            with self.subTest(operation=operation):
                _, auth = self.login()
                digest = self.service._digest(b"session:", auth.token)
                self.db.execute(f"UPDATE temp.b11_sessions SET {column}=? WHERE token_hash=?",
                                (self.now + 1, digest))
                req = self.client_request(auth, operation)
                original = self.service._verify_client
                self.service._verify_client = self.delayed(original, 1)
                try:
                    action = (lambda: self.service.protected(req, "read", b"",
                               lambda *a: self.fail("expired handler"))) if operation == "read" else (
                               lambda: self.service.rotate(req))
                    self.assert_callback_rollback(action)
                finally:
                    self.service._verify_client = original

    def test_freshness_expiry_during_verification(self):
        _, auth = self.login()
        self.fresh_until = self.utc + timedelta(seconds=1)
        req = self.client_request(auth)
        original = self.service._verify_client
        # A newer proof after callback must not conceal the earlier expiry.
        self.service._verify_client = self.delayed(original, 1,
            change=lambda: setattr(self, "fresh_until", self.utc + timedelta(days=1)))
        self.assert_callback_rollback(lambda: self.service.protected(req, "read", b"",
                                      lambda *a: self.fail("expired freshness handler")))
        self.service._verify_client = original
        pre = self.service.start(ORIGIN)
        recovery = self.service.recover(self.bind(pre, recovery=True))
        self.fresh_until = self.utc + timedelta(seconds=1)
        original = self.service._challenge
        self.service._challenge = self.delayed(original, 1)
        self.assert_callback_rollback(lambda: self.service.options(self.request(recovery)))
        self.service._challenge = original

    def test_authority_callback_deadline_and_successful_rotation_cap(self):
        pre = self.service.start(ORIGIN)
        self.advance(299)
        original = self.service._authority._freshness_for
        self.service._authority._freshness_for = self.delayed(original, 1)
        self.assert_callback_rollback(lambda: self.service.complete(self.bind(pre)))
        self.service._authority._freshness_for = original
        _, auth = self.login()
        digest = self.service._digest(b"session:", auth.token)
        absolute = self.db.execute("SELECT absolute_until FROM temp.b11_sessions WHERE token_hash=?",
                                   (digest,)).fetchone()[0]
        original = self.service._verify_client
        self.service._verify_client = self.delayed(original, 5)
        rotated = self.service.rotate(self.client_request(auth, "rotate"))
        digest = self.service._digest(b"session:", rotated.token)
        self.assertEqual(self.db.execute("SELECT absolute_until,idle_until FROM temp.b11_sessions WHERE token_hash=?",
                                        (digest,)).fetchone(), (absolute, self.now + 1800))
        self.service._verify_client = original

    def test_server_purge_and_stale_authority(self):
        _, auth = self.login()
        # Administrative purge is independent of browser rate saturation.
        self.service._window = int(self.now // 60)
        self.service._counts[("protected",None)] = 1200
        self.service.revoke_account(self.a)
        self.advance(60)
        with self.assertRaises(AccessDenied):
            self.read(self.request(auth))
        _, auth = self.login()
        self.fresh_until = self.utc
        with self.assertRaises(AccessDenied):
            self.read(self.client_request(auth))


if __name__ == "__main__":
    unittest.main()
